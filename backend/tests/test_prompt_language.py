import ast
import asyncio
import json
import re
import unicodedata
import unittest
from pathlib import Path
from string import Formatter
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import app as app_package
import app.database  # Initialize model metadata in application startup order.
from app.services.ai_service import AIService
from app.services.json_helper import as_text, loads_json, numbers
from app.services.chapter_context_service import closing_passage, describe_relationships
from app.services.prose_guard import stop_loops
from app.services.prompt_language import (
    premise,
    PromptLanguageMiddleware, catalog, clip, count_words, language, localized, localized_skill, style_text, text_length, tr, with_language,
)
from app.services.prompt_service import PromptService
from app.services.skill_loader import get_all_skills_cached


def variables(template):
    return {name for _, name, _, _ in Formatter().parse(template) if name}


class PromptLanguageTests(unittest.IsolatedAsyncioTestCase):
    def test_catalogs(self):
        originals = {k: v for k, v in vars(PromptService).items() if k.isupper() and isinstance(v, str)}
        for locale in ("vi-VN", "en-US"):
            token = language.set(locale)
            try:
                self.assertEqual(set(catalog(locale)), set(originals))
                for key, original in originals.items():
                    with self.subTest(locale=locale, key=key):
                        template = PromptService.default_template(key)
                        self.assertNotRegex(template, r"[一-鿿]")
                        self.assertEqual(variables(original), variables(template))
                        args = dict.fromkeys(variables(original), "value")
                        args["scene_field"] = ""
                        formatted = PromptService.format_prompt(template, **args)
                        if "{{" in template:
                            example = re.search(r"(?m)^[{\[]\n", formatted)
                            self.assertIsNotNone(example)
                            json.loads(formatted[example.start():])
                defaults = PromptService.get_all_system_templates()
                for item in defaults:
                    self.assertNotRegex(item["content"], r"[一-鿿]", item["template_key"])
            finally:
                language.reset(token)

    def test_context_translations(self):
        """Every string that code wraps in tr() is translated with the same placeholders."""
        app = Path(app_package.__file__).parent
        entries = json.loads((app / "services/prompts/context.json").read_text(encoding="utf-8"))
        used = {
            node.args[0].value
            for path in app.rglob("*.py")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr"
            and node.args and isinstance(node.args[0], ast.Constant)
        }
        self.assertEqual(used - set(entries), set())
        # The built-in relationship types are stored in Chinese and looked up by value.
        types = (app / "init_relationship_types.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'"(?:reverse_)?name": "([^"]+)"', types)) - set(entries), set())
        placeholders = lambda text: sorted(re.findall(r"\{\d[^}]*\}", text))
        for source, entry in entries.items():
            self.assertEqual(set(entry), {"vi-VN", "en-US"}, source)
            for text in entry.values():
                self.assertNotRegex(text, r"[一-鿿]", source)
                self.assertEqual(placeholders(source), placeholders(text), source)

    def test_context_follows_language(self):
        project = SimpleNamespace(value="未设定")
        for locale, label, missing in (
            ("zh-CN", "第3章《A》", "未设定"),
            ("vi-VN", "Chương 3 “A”", "Chưa xác định"),
            ("en-US", "Chapter 3 “A”", "Not specified"),
        ):
            token = language.set(locale)
            try:
                self.assertEqual(tr("第{0}章《{1}》", 3, "A"), label)
                self.assertEqual(PromptService.format_prompt("{x}", x=project.value), missing)
                self.assertEqual(PromptService.format_prompt("{x}", x="{Lan} 未设定的命运"), "{Lan} 未设定的命运")
            finally:
                language.reset(token)

    def test_book_import_splits_vietnamese_and_english_chapters(self):
        from app.services.book_import_service import BookImportService
        from app.services.txt_parser_service import txt_parser_service

        body = "Mưa rơi trên mái ngói.\n\nHồi năm ấy cô mới năm tuổi\n\nCô im lặng."
        cases = (
            (["Chương 1 Con dấu lạ", "Chương 2: Bến ghe", "CHƯƠNG BA"], ["Con dấu lạ", "Bến ghe", "CHƯƠNG BA"]),
            (["Hồi thứ nhất: Mưa", "Hồi 2 - Nắng"], ["Mưa", "Nắng"]),
            (["Chapter One", "Chapter 2 The Tide", "CHAPTER III: Static"], ["Chapter One", "The Tide", "Static"]),
            (["第1章 雨夜", "第二章 码头"], ["雨夜", "码头"]),
        )
        strip = BookImportService._strip_chapter_prefix
        for headings, titles in cases:
            with self.subTest(headings=headings):
                text = "\n\n".join(f"{heading}\n\n{body}" for heading in headings)
                chapters = txt_parser_service.split_chapters(text)
                if headings[0].startswith("第"):  # weak headings still apply to Chinese text
                    chapters = [c for c in chapters if c["title"] in headings]
                else:
                    self.assertTrue(all(c["content"] == body for c in chapters))
                self.assertEqual([strip(None, c["title"]) for c in chapters], titles)
        decomposed = unicodedata.normalize("NFD", "Chương 1 Mưa")
        self.assertEqual(strip(None, decomposed), "Mưa")
        for prose in ("Hồi năm ấy tôi còn nhỏ", "Hồi 5 tuổi, tôi hay khóc", "Chapter and verse", "Chương trình học"):
            self.assertFalse(txt_parser_service._is_strong_heading(prose), prose)

    def test_relationships_name_whose_view_it_is(self):
        def rel(a, b, name):
            return SimpleNamespace(character_from_id=a, character_to_id=b, relationship_name=name)

        names = {"ha": "Thu Hạ", "ba": "Bà Thanh", "hung": "Hùng"}
        rels = [rel("ha", "ba", "bà nội"), rel("ba", "ha", "cháu gái"), rel("hung", "ba", "nhân chứng")]
        for locale, expected in (
            ("vi-VN", "với Thu Hạ: cháu gái; theo Hùng: nhân chứng"),
            ("en-US", "with Thu Hạ: cháu gái; as Hùng sees it: nhân chứng"),
            ("zh-CN", "与Thu Hạ：bà nội；与Thu Hạ：cháu gái；与Hùng：nhân chứng"),
        ):
            token = language.set(locale)
            try:
                self.assertEqual(describe_relationships("ba", rels, names), expected)
                stored = describe_relationships("ha", [rel("ha", "hung", "朋友")], names)
                self.assertEqual(stored, localized("với Hùng: bạn bè", "with Hùng: friend", "与Hùng：朋友"))
            finally:
                language.reset(token)

    def test_premise_reaches_only_translated_prompts(self):
        for locale, expected in (("vi-VN", "Mai sửa đồng hồ {cũ}"), ("en-US", "Mai sửa đồng hồ {cũ}"), ("zh-CN", None)):
            token = language.set(locale)
            try:
                text = premise("Mai sửa đồng hồ {cũ}")
                self.assertEqual(expected in text if expected else text == "", True)
                self.assertEqual(premise(None), "")
            finally:
                language.reset(token)

    def test_model_text_fields_survive_wrong_shapes(self):
        self.assertIsNone(as_text(None))
        self.assertEqual(as_text("một"), "một")
        self.assertEqual(as_text(["một", {"hai": 2}, None]), "một\nhai: 2")
        self.assertEqual(loads_json('{"a": "Cô nói “đi đi” rồi quay đi."}'), {"a": "Cô nói “đi đi” rồi quay đi."})

    def test_ollama_thinking_switch(self):
        """Ollama ignores chat_template_kwargs, so it needs its own field."""
        def body(provider):
            service = AIService(api_provider=provider, api_key="x", api_base_url="http://localhost/v1", disable_thinking=True)
            return service._openai_provider.client.extra_body

        self.assertEqual(body("ollama"), {"reasoning_effort": "none"})
        self.assertEqual(body("openai"), {"chat_template_kwargs": {"enable_thinking": False}})

    def test_keyword_position_in_original_text(self):
        from app.services.plot_analyzer import PlotAnalyzer

        text = "“Wait,” she said. “This isn’t a *mistake*. It’s a grave—ours.” 她说：“走吧，快走。”"
        for keyword, expected in (
            ("she said", "she said"),
            ("it's a grave-ours", "It’s a grave—ours"),
            ("isn't a mistake", "isn’t a *mistake"),
            ("走吧快走", "走吧，快走"),
        ):
            start, length = PlotAnalyzer._find_text_position(None, text, keyword)
            self.assertEqual(text[start:start + length], expected)
        self.assertEqual(PlotAnalyzer._find_text_position(None, text, "not there"), (-1, 0))
        self.assertEqual(PlotAnalyzer._find_text_position(None, text, "……"), (-1, 0))

    def test_chapter_length_follows_the_text(self):
        """The stored number must not depend on the interface language of whoever saves."""
        cases = {
            "Thu Hạ mở nắp đồng hồ.\n\n– Ai đấy?  ": 9,
            "The radio hummed.": 3,
            "她打开怀表，指针倒转。": 11,
            "Cô đọc hai chữ 茶館 trên biển.": 7,
            "你": 1,
            "": 0,
            "  \n": 0,
            None: 0,
        }
        for locale in ("vi-VN", "zh-CN"):
            token = language.set(locale)
            try:
                for text, expected in cases.items():
                    self.assertEqual(count_words(text), expected, text)
            finally:
                language.reset(token)

    def test_prose_requests_never_mention_json(self):
        for locale in ("vi-VN", "en-US", "zh-CN"):
            token = language.set(locale)
            try:
                general, prose = with_language("Custom"), with_language("Custom", prose=True)
                self.assertTrue(prose.startswith("Custom\n\n"))
                if locale == "zh-CN":
                    self.assertEqual(prose, general)
                else:
                    self.assertIn("JSON", general)
                    self.assertNotRegex(prose, r"JSON|\bID|mã quy ước|enum")
            finally:
                language.reset(token)

    def test_configured_ollama_is_recognized(self):
        """The settings layer must hand over "ollama", not its OpenAI-compatible alias."""
        from app.api.settings import _build_ai_service_from_config

        def build(provider):
            config = {"api_provider": provider, "api_key": "x", "api_base_url": "http://localhost/v1", "llm_model": "m"}
            return _build_ai_service_from_config(config=config, user_id="u", db=None, enable_mcp=False)

        self.assertEqual(build("ollama")._prose_provider.client.extra_body, {"presence_penalty": 1.0})
        self.assertEqual(build("ollama").api_provider, "openai")
        self.assertIsNone(build("mumu")._prose_provider)

    def test_previous_chapter_excerpt(self):
        chapter = "\n\n".join(f"đoạn {i} " + "từ " * 58 for i in range(6))
        token = language.set("vi-VN")
        try:
            excerpt = closing_passage(chapter)
            self.assertEqual([p[:6] for p in excerpt.split("\n\n")], ["đoạn 5"])
            self.assertEqual(closing_passage("Một.\n\n" + "Câu này có năm từ. " * 40).split(), "Câu này có năm từ.".split() * 16)
            self.assertEqual(closing_passage("từ " * 500).split(), ["từ"] * 500)
            self.assertEqual(closing_passage(""), "")
            language.set("zh-CN")
            self.assertEqual(closing_passage(chapter), chapter)
        finally:
            language.reset(token)

    async def test_repetition_penalty_only_for_local_prose(self):
        """JSON steps, Chinese and other services keep the request they always sent."""
        async def penalty(provider, locale, prose):
            service = AIService(api_provider=provider, api_key="x", api_base_url="http://localhost/v1")
            sent = []

            def provider_stream(prov):
                async def stream(**kwargs):
                    sent.append(prov.client.extra_body.get("presence_penalty"))
                    yield "text"
                return stream

            for prov in filter(None, (service._openai_provider, service._prose_provider)):
                prov.generate_stream = provider_stream(prov)
            token = language.set(locale)
            try:
                async for _ in service.generate_text_stream(prompt="x", auto_mcp=False, prose=prose):
                    pass
            finally:
                language.reset(token)
            return sent

        self.assertEqual(await penalty("ollama", "vi-VN", True), [1.0])
        self.assertEqual(await penalty("ollama", "en-US", True), [1.0])
        self.assertEqual(await penalty("ollama", "vi-VN", False), [None])
        self.assertEqual(await penalty("ollama", "zh-CN", True), [None])
        self.assertEqual(await penalty("openai", "vi-VN", True), [None])

    def test_list_example_has_the_requested_size(self):
        class Values(dict):
            def __missing__(self, key):
                return "x"

        numbers = dict(chapter_count=3, target_chapter_count=3, start_chapter=4, end_chapter=6, start_index=4, end_index=6)
        for locale in ("vi-VN", "en-US"):
            token = language.set(locale)
            try:
                for name, first in (("OUTLINE_CREATE", 1), ("OUTLINE_CONTINUE", 4), ("OUTLINE_EXPAND_SINGLE", 1), ("OUTLINE_EXPAND_MULTI", 4)):
                    template = PromptService.default_template(name)
                    fields = Values({n: "x" for _, n, _, _ in Formatter().parse(template) if n} | {"scene_field": ""})
                    fields.update({k: v for k, v in numbers.items() if k in fields})
                    prompt = PromptService.format_prompt(template, **fields)
                    items = json.loads(prompt[prompt.rfind("\n[\n"):])
                    self.assertEqual([i.get("sub_index", i.get("chapter_number")) for i in items], list(range(first, first + 3)), name)
                    self.assertIn("3", prompt[:prompt.rfind("\n[\n")].splitlines()[-1], name)
                self.assertEqual(PromptService.format_prompt("a {chapter_count}\n[\n1]", chapter_count=3), "a 3\n[\n1]")
            finally:
                language.reset(token)

    async def test_empty_prose_is_an_error(self):
        """An answer spent entirely on thinking must not replace a chapter with nothing."""
        async def generate(prose, *chunks):
            service = AIService(api_provider="ollama", api_key="x", api_base_url="http://localhost/v1")

            async def stream(**kwargs):
                for chunk in chunks:
                    yield chunk

            for prov in filter(None, (service._openai_provider, service._prose_provider)):
                prov.generate_stream = stream
            return [c async for c in service.generate_text_stream(prompt="x", auto_mcp=False, prose=prose)]

        for locale, message in (("vi-VN", "Mô hình không trả về"), ("en-US", "returned no text"), ("zh-CN", "没有返回")):
            token = language.set(locale)
            try:
                with self.assertRaisesRegex(ValueError, message):
                    await generate(True, "\n", {"finish_reason": "length"})
                self.assertIn("text", await generate(True, "text"))
                self.assertEqual(await generate(False, "\n"), ["\n"])
            finally:
                language.reset(token)

    async def test_prose_loops_are_cut(self):
        async def run(text, size):
            closed = []

            async def source():
                try:
                    yield {"usage": {}}
                    for i in range(0, len(text), size):
                        yield text[i:i + size]
                finally:
                    closed.append(True)

            chunks = [c async for c in stop_loops(source())]
            self.assertEqual(chunks[0], {"usage": {}})
            self.assertEqual(closed, [True])
            return "".join(chunks[1:])

        opening = "Mai mở ngăn kéo.\n\n"
        scene = "\n\n".join(f"“Cháu tìm gì?”\nBà nội hỏi lần {i}, tay vẫn cầm chiếc chổi lông gà bên cửa.  " for i in range(5)) + "\n\n"
        refrain = opening + scene + opening + "“Cháu tìm gì?”\nLần này không ai trả lời."
        for size in (1, 7, 1000, 10000):
            with self.subTest(size=size):
                self.assertEqual((await run(opening + scene * 6, size)).strip(), (opening + scene).strip())
                self.assertEqual(await run(refrain, size), refrain)
                self.assertEqual(await run(opening + opening, size), opening + opening)

    def test_context_budget_follows_language(self):
        token = language.set("zh-CN")
        try:
            self.assertEqual(clip("一二三四", 2), "一二")
            self.assertEqual(clip("一二三四", 2, "..."), "一二...")
            self.assertEqual(text_length("一二三"), 3)
            language.set("vi-VN")
            self.assertEqual(clip("một hai ba bốn", 3), "một hai…")
            self.assertEqual(clip("một hai", 3), "một hai")
            self.assertEqual(clip(None, 3), "")
            self.assertEqual(text_length("một hai ba"), 3)
        finally:
            language.reset(token)

    async def test_request_isolation(self):
        async def endpoint(scope, receive, send):
            await asyncio.sleep(0)
            self.assertEqual(language.get(), scope["expected"])
            self.assertIn(scope["marker"], with_language("Custom"))
            self.assertIn(scope["marker"], await PromptService.get_template_with_fallback("WORLD_BUILDING"))

        middleware = PromptLanguageMiddleware(endpoint)

        async def request(headers, query, expected, marker):
            await middleware({"type": "http", "headers": headers, "query_string": query,
                              "expected": expected, "marker": marker}, None, None)

        await asyncio.gather(
            request([(b"x-ui-language", b"vi-VN"), (b"accept-language", b"en")], b"", "vi-VN", "tiếng Việt"),
            request([], b"ui_language=en-US", "en-US", "English"),
            request([], b"", "zh-CN", "。"),
        )
        self.assertEqual(language.get(), "zh-CN")

    async def test_custom_content(self):
        db = Mock()
        db.execute = AsyncMock()
        result = Mock()
        db.execute.return_value = result
        result.scalar_one_or_none.return_value = SimpleNamespace(template_name="Custom", template_content="Custom {title}")
        language.set("vi-VN")
        self.assertEqual(await PromptService.get_template("WORLD_BUILDING", "user", db), "Custom {title}")
        self.assertEqual(style_text(SimpleNamespace(style_type="custom", prompt_content="Custom")), "Custom")
        for skill in get_all_skills_cached():
            edited = {**skill, "content": "Custom"}
            self.assertIs(localized_skill(edited), edited)

    async def test_localized_skills_fit_the_context_window(self):
        for locale in ("vi-VN", "en-US"):
            language.set(locale)
            for skill in get_all_skills_cached():
                with self.subTest(locale=locale, skill=skill["name"]):
                    content = localized_skill(skill)["content"]
                    self.assertNotRegex(content, r"[\u4e00-\u9fff]")
                    self.assertLess(len(content), 2000)
        skill = next(s for s in get_all_skills_cached() if s["name"] == "story-long-write")
        translated = {**skill, "references": {"notes": "Translated reference"}}
        self.assertIn("Translated reference", localized_skill(translated)["content"])

    async def test_state_changes_are_read_in_every_language(self):
        from app.services.character_state_update_service import (
            INTIMACY_ADJUSTMENTS, LOYALTY_ADJUSTMENTS, _keyword_delta,
        )
        cases = {
            "关系改善": 10, "不信任": -15,
            "bắt đầu tin tưởng": 10, "không tin tưởng nữa": -15, "từ xa cách sang gần gũi": 15,
            "yêu cầu giữ bí mật": 0, "cảnh giác hơn trước": -5,
            "starts to trust her": 10, "no longer trusts him": -15, "from distant to closer": 15,
            "gloves off": 0, "trust → suspicion": -10,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(_keyword_delta(text, INTIMACY_ADJUSTMENTS), expected)
        self.assertEqual(_keyword_delta("trung thành -> nghi ngờ", LOYALTY_ADJUSTMENTS), -10)
        self.assertEqual(_keyword_delta("loyalty decreases", LOYALTY_ADJUSTMENTS), -10)

    def test_focus_names_with_notes_still_match_characters(self):
        from app.services.chapter_context_service import match_characters
        cast = [SimpleNamespace(name=n) for n in ("Lê Thu Hạ", "Trần Văn Hùng", "Morag Sinclair", "Lê Thị Hạ", "林晓")]
        cases = [
            (["Lê Thu Hạ (đạt được sự giải tỏa)"], ["Lê Thu Hạ"]),
            (["Thu Hạ", {"name": "Trần Văn Hùng"}], ["Lê Thu Hạ", "Trần Văn Hùng"]),
            (["Morag"], ["Morag Sinclair"]),
            (["林晓（主角）"], ["林晓"]),
            (["Hạ"], []),
            (["", None, "Người lạ"], []),
        ]
        for names, expected in cases:
            with self.subTest(names=names):
                self.assertEqual([c.name for c in match_characters(cast, names)], expected)

    def test_quoted_numbers_become_numbers(self):
        from app.services.plot_analyzer import NUMERIC_FIELDS
        self.assertEqual(
            numbers({"scores": {"overall": "7.5", "pacing": "6,0"}, "pacing": "varied",
                     "hooks": [{"strength": "08", "keyword": "12"}]}, NUMERIC_FIELDS),
            {"scores": {"overall": 7.5, "pacing": 6.0}, "pacing": "varied",
             "hooks": [{"strength": 8, "keyword": "12"}]},
        )

    def test_analysis_template_has_no_scores_to_copy(self):
        for locale in ("vi-VN", "en-US"):
            example = catalog(locale)["PLOT_ANALYSIS"].rpartition('"scores"')[2]
            self.assertNotRegex(example, r"[1-9]\.\d")

    async def test_worker_restores_job_language(self):
        from app.services.background_task_service import BackgroundTaskService
        service = BackgroundTaskService()
        service._is_task_cancelled = AsyncMock(return_value=False)
        queue = service._ensure_user_queue("u")
        observed = []

        async def job(*args):
            observed.append(language.get())

        for locale in ("en-US", "vi-VN", "zh-CN"):
            await queue.put(dict(task_id=locale, language=locale, task_func=job,
                                 args={"user_id": "u", "extra_args": []}, kwargs={}))
        worker = asyncio.create_task(service._user_worker_loop("u"))
        try:
            await asyncio.wait_for(queue.join(), timeout=5)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        self.assertEqual(observed, ["en-US", "vi-VN", "zh-CN"])


if __name__ == "__main__":
    unittest.main()
