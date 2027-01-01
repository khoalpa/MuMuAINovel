import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database  # Initialize model metadata in application startup order.
from app.api import inspiration, settings as settings_api, wizard_stream
from app.models.project import Project
from app.models.settings import Settings
from app.services import token_limit
from app.services.ai_clients.gemini_client import GeminiClient
from app.services.ai_service import AIService
from app.services.plot_analyzer import PlotAnalyzer
from app.services.prompt_language import language
from app.services.token_limit import NEED, TruncatedReply, model_limits, require_complete, suggest

REPLY = json.dumps([{"title": "Đêm [1]", "summary": "Linh nói: \"Đi {ngay}\"\n"}, {"title": "Sáng"}], ensure_ascii=False)
CUT = REPLY[:60]


class FakeProvider:
    """Answers each request with the next (text, finish reason) pair, the last one again and again."""

    def __init__(self, *replies):
        self.replies = replies
        self.requests = []

    def _next(self, options):
        self.requests.append(options)
        return self.replies[min(len(self.requests), len(self.replies)) - 1]

    async def generate(self, **options):
        text, reason = self._next(options)
        return {"content": text, "finish_reason": reason}

    async def generate_stream(self, **options):
        text, reason = self._next(options)
        for start in range(0, len(text), 20):
            yield text[start:start + 20]
        yield {"finish_reason": reason}


def service(*replies, limit=4096):
    ai = AIService(api_provider="ollama", default_model="m", default_max_tokens=limit, enable_mcp=False)
    provider = FakeProvider(*replies)
    ai._get_provider = lambda *_: provider
    ai._prose_provider = None
    return ai, provider


async def read(stream):
    return "".join([chunk async for chunk in stream])


class TruncatedReplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        token = language.set("vi-VN")
        self.addCleanup(language.reset, token)

    def test_every_cut_json_is_noticed_and_a_whole_one_is_not(self):
        for reply in (REPLY, f"```json\n{REPLY}\n```", f"<think>Hai mục.</think>{REPLY}"):
            for reason in ("length", "max_tokens", "MAX_TOKENS"):
                require_complete(reply, reason, 4096)
                require_complete(reply + "\n\nGhi chú: còn", reason, 4096)
        for end in range(len(REPLY)):
            require_complete(REPLY[:end], "stop", 4096)  # bad JSON for another reason: retried as before
            with self.assertRaises(TruncatedReply, msg=REPLY[:end]) as caught:
                require_complete(REPLY[:end], "length", 4096)
        self.assertEqual(caught.exception.limit, 4096)
        for nothing in ("", None, "Xin lỗi, tôi"):
            with self.assertRaises(TruncatedReply):
                require_complete(nothing, "length", 4096)

    async def test_stream_reports_the_limit_it_used(self):
        ai, _ = service((CUT, "length"))
        for options, limit in (({}, 4096), ({"max_tokens": 900}, 900)):
            with self.assertRaisesRegex(TruncatedReply, f" {limit} "):
                await read(ai.generate_text_stream("p", **options))
        ai, _ = service((REPLY, "length"))
        self.assertEqual(await read(ai.generate_text_stream("p")), REPLY)

    async def test_cut_prose_is_kept(self):
        ai, _ = service(("Đêm xuống. Linh", "length"))
        self.assertEqual(await read(ai.generate_text_stream("p", prose=True)), "Đêm xuống. Linh")

    async def test_json_call_does_not_repeat_a_cut_request(self):
        ai, provider = service((CUT, "length"))
        with self.assertRaises(TruncatedReply):
            await ai.call_with_json_retry("p", max_retries=3)
        self.assertEqual(len(provider.requests), 1)

        ai, provider = service((CUT, "stop"), (REPLY, "stop"))  # broken for another reason
        self.assertEqual(await ai.call_with_json_retry("p", max_retries=3), json.loads(REPLY))
        self.assertEqual(len(provider.requests), 2)

    async def test_analysis_and_inspiration_stop_after_one_request(self):
        ai, provider = service((CUT, "length"))
        retried = AsyncMock()
        with self.assertRaises(TruncatedReply):
            await PlotAnalyzer(ai).analyze_chapter(1, "Một", "Nội dung", 2, on_retry=retried)
        self.assertEqual((len(provider.requests), retried.await_count), (1, 0))

        request = SimpleNamespace(state=SimpleNamespace(user_id="u"))
        for call, data in (
            (inspiration.generate_options, {"step": "title", "context": {"initial_idea": "x", "description": "x"}}),
            (inspiration.refine_options, {"step": "title", "context": {"initial_idea": "x"}, "feedback": "y"}),
        ):
            ai, provider = service((CUT, "length"))
            with patch.object(inspiration.PromptService, "get_template", AsyncMock(return_value="Tạo lựa chọn")):
                answer = await call(data, request, db=None, ai_service=ai)
            self.assertEqual(answer["error"], str(TruncatedReply(4096)))
            self.assertEqual(len(provider.requests), 1)

    async def test_gemini_reports_the_limit(self):
        def answer(request):
            whole = {"candidates": [{"content": {"parts": [{"text": CUT}]}, "finishReason": "MAX_TOKENS"}]}
            if "stream" in request.url.path:
                open_part = {"candidates": [{"content": {"parts": [{"text": CUT[:10]}]}}]}
                last = {"candidates": [{"content": {"parts": [{"text": CUT[10:]}]}, "finishReason": "MAX_TOKENS"}]}
                return httpx.Response(200, text="".join(f"data: {json.dumps(part)}\n\n" for part in (open_part, last)))
            return httpx.Response(200, json=whole)

        client = GeminiClient("key")
        client.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        messages = [{"role": "user", "content": "p"}]
        self.assertEqual((await client.chat_completion(messages, "g", 0.7, 100))["finish_reason"], "length")
        chunks = [chunk async for chunk in client.chat_completion_stream(messages, "g", 0.7, 100)]
        self.assertEqual("".join(chunk.get("content", "") for chunk in chunks), CUT)
        self.assertEqual(chunks[-1], {"finish_reason": "length"})


class WithDatabase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        token = language.set("vi-VN")
        self.addCleanup(language.reset, token)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(app.database.Base.metadata.create_all)
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)()

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()


class WizardTests(WithDatabase):
    async def test_every_step_reports_the_cut_once(self):
        self.db.add(Project(id="p", user_id="u", title="Mơ", genre="Tâm lý", world_rules="Không"))
        await self.db.commit()
        for run, data in (
            (wizard_stream.world_building_generator, {"title": "A", "description": "B", "theme": "C", "genre": "D"}),
            (wizard_stream.world_building_regenerate_generator, None),
            (wizard_stream.career_system_generator, {"project_id": "p"}),
            (wizard_stream.characters_generator, {"project_id": "p", "count": 5}),
            (wizard_stream.outline_generator, {"project_id": "p", "chapter_count": 3}),
        ):
            with self.subTest(run.__name__):
                ai, provider = service((CUT, "length"))
                stream = run("p", {"user_id": "u"}, self.db, ai) if data is None else run({**data, "user_id": "u"}, self.db, ai)
                events = [json.loads(e.split("data: ", 1)[1]) for e in [x async for x in stream] if "data: " in e]
                errors = [e["error"] for e in events if e["type"] == "error"]
                self.assertEqual(len(errors), 1)
                self.assertIn(str(TruncatedReply(4096)), errors[0])
                self.assertEqual(len(provider.requests), 1)


class SuggestionTests(WithDatabase):
    def test_suggested_limit(self):
        def number(*args, **options):
            return suggest(*args, **options)["suggested"]
        self.assertEqual(number(16384), 8192)
        self.assertEqual(number(1_000_000, 65536), 8192)
        self.assertEqual(number(16384, 6000), 5632)    # the service allows shorter answers only
        self.assertEqual(number(8192), 4096)           # little memory: half for the answer
        self.assertEqual(number(None), None)           # unknown: no guess beforehand
        # After a cut answer: the next step that the model has room for, or none.
        self.assertEqual(number(16384, cut_at=4096), 8192)
        self.assertEqual(number(16384, cut_at=8192), None)
        self.assertEqual(number(32768, cut_at=8192), 16384)
        self.assertEqual(number(8192, cut_at=2048), 4096)
        self.assertEqual(number(None, cut_at=4096), 8192)
        self.assertEqual(number(None, cut_at=32768), None)
        for context in (*range(600, 60000, 700), None):
            for cut_at in (0, 500, 2000, 4096, 9000, 40000):
                found = suggest(context, None, cut_at)
                if found["suggested"]:
                    self.assertGreater(found["suggested"], cut_at)
                    self.assertLessEqual(found["suggested"], found["ceiling"] or 32768)

    async def limits(self, provider, url, answers, model="qwen3:8b", context_setting=None):
        seen = []

        def answer(request):
            seen.append(request)
            body = answers.get(request.url.path)
            return httpx.Response(404) if body is None else httpx.Response(200, json=body)

        real = httpx.AsyncClient
        with patch.object(token_limit.httpx, "AsyncClient", lambda **o: real(transport=httpx.MockTransport(answer), **o)), \
                patch.object(token_limit.app_settings, "ollama_context_length", context_setting):
            return await model_limits(provider, "secret", url, model), seen

    async def test_ollama_memory(self):
        show = {"model_info": {"general.architecture": "qwen3", "qwen3.context_length": 40960}, "parameters": "top_k 20\ntemperature 0.6"}
        running = {"models": [{"name": "qwen3:8b", "context_length": 12288}]}
        bundled, other = "http://ollama:11434/v1", "http://host.docker.internal:11434/v1/"
        for url, answers, setting, expected in (
            (bundled, {"/api/show": show}, 16384, 16384),
            (bundled, {"/api/show": show}, 99999, 40960),                        # the model cannot use more
            (bundled, {"/api/show": {**show, "parameters": "num_ctx                        8192\nstop \"x\""}}, 16384, 8192),
            (other, {"/api/show": show, "/api/ps": running}, 16384, 12288),      # the setting is not about that server
            (other, {"/api/show": show, "/api/ps": {"models": []}}, 16384, None),
            (bundled, {}, 16384, None),                                          # no such model
        ):
            limits, _ = await self.limits("ollama", url, answers, context_setting=setting)
            self.assertEqual(limits, (expected, None))

    async def test_limits_of_other_services(self):
        entries = {"data": [
            {"id": "a", "context_length": 200000, "top_provider": {"max_completion_tokens": 64000}},
            {"id": "b", "max_model_len": 32768}, {"id": "c", "object": "model"},
        ]}
        for model, expected in (("a", (200000, 64000)), ("b", (32768, None)), ("c", (None, None)), ("z", (None, None))):
            limits, seen = await self.limits("openai", "https://x.example/v1", {"/v1/models": entries}, model)
            self.assertEqual(limits, expected)
            self.assertEqual(seen[0].headers["authorization"], "Bearer secret")
        limits, _ = await self.limits("gemini", "https://g.example/v1beta", {
            "/v1beta/models/g": {"inputTokenLimit": 1048576, "outputTokenLimit": 65536}}, "g")
        self.assertEqual(limits, (1048576, 65536))
        with self.assertLogs(token_limit.logger.name, "WARNING") as logs:
            limits, _ = await self.limits("gemini", "https://g.example/v1beta", {}, "g")
        self.assertEqual(limits, (None, None))
        self.assertNotIn("secret", str(logs.output))

    async def test_endpoint(self):
        user = SimpleNamespace(user_id="u")
        ask = settings_api.suggest_token_limit
        request = settings_api.TokenLimitRequest
        with patch.object(settings_api, "model_limits", AsyncMock(return_value=(16384, None))) as limits, \
                patch.object(settings_api, "validate_ai_http_url", lambda url: url):
            self.assertEqual((await ask(request(), user, self.db))["current"], None)
            limits.assert_not_awaited()  # nothing saved yet and no model given
            self.db.add(Settings(user_id="u", api_provider="ollama", api_base_url="http://ollama:11434/v1", llm_model="qwen3:8b", max_tokens=4096))
            await self.db.commit()
            found = await ask(request(cut_at=4096), user, self.db)
            self.assertEqual(found, {"suggested": 8192, "need": NEED, "ceiling": 9384, "context": 16384, "current": 4096})
            self.assertEqual(limits.await_args.args, ("ollama", "ollama", "http://ollama:11434/v1", "qwen3:8b"))
            # The form decides over the saved settings.
            await ask(request(provider="gemini", api_key="k", api_base_url="https://g.example", llm_model="g"), user, self.db)
            self.assertEqual(limits.await_args.args, ("gemini", "k", "https://g.example", "g"))

    async def test_raising_the_limit_changes_nothing_else(self):
        user = SimpleNamespace(user_id="u")
        self.db.add(Settings(user_id="u", api_provider="ollama", api_key="k", llm_model="qwen3:8b", temperature=0.3, max_tokens=4096, disable_thinking=True))
        await self.db.commit()
        saved = await settings_api.save_settings(settings_api.SettingsCreate(max_tokens=8192), user, self.db)
        self.assertEqual(
            (saved.max_tokens, saved.api_provider, saved.api_key, saved.llm_model, saved.temperature, saved.disable_thinking),
            (8192, "ollama", "k", "qwen3:8b", 0.3, True),
        )


if __name__ == "__main__":
    unittest.main()
