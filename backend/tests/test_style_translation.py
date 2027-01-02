"""Translating writing styles: what goes to the model, what does not, and the API."""
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app as app_package
import app.database as database  # Initialize model metadata in application startup order.
from app.api import prompt_workshop, writing_styles
from app.api.settings import get_user_ai_service
from app.models.writing_style import WritingStyle
from app.services.prompt_language import language
from app.services.style_translation import StyleTranslation
from app.services.token_limit import TruncatedReply

RESOURCES = json.loads((Path(app_package.__file__).parent / "services/prompts/style-translation.json").read_text(encoding="utf-8"))
WORDS = "、".join(["轰", "炸开", "就像是", "嘴角勾起", "顿时", "紧锁", "立刻", "连忙", "显然", "似乎", "沉重", "淡淡", "嘴角勾起一个……的弧度"])


def sent(prompt):
    """The lines of a request."""
    return re.findall(r"(?m)^vi_\d+: (.*)$", prompt.split("\n\n")[0])


class Model:
    """Answers each line with the next of its answers, by default with a fixed translation."""

    def __init__(self, **answers):
        self.answers = {source: list(results) for source, results in answers.items()}
        self.requests = []

    async def call_with_json_retry(self, prompt, **options):
        self.requests.append(sent(prompt))
        self.prompt, self.options = prompt, options
        reply = {}
        for number, line in enumerate(self.requests[-1], 1):
            results = self.answers.get(line)
            reply[f"vi_{number}"] = results.pop(0) if results else f"dịch {len(line)}"
        return reply


class TranslationTests(unittest.IsolatedAsyncioTestCase):
    async def translate(self, *texts, model=None, locale="vi-VN"):
        self.model = model or Model()
        token = language.set(locale)
        try:
            job = StyleTranslation(self.model, texts)
            for batch in job.batches:
                await job.translate(batch)
            return job.results()
        finally:
            language.reset(token)

    async def text(self, *texts, **options):
        return [result["text"] for result in await self.translate(*texts, **options)]

    def test_resources(self):
        for locale in ("vi-VN", "en-US"):
            for source, entry in RESOURCES["terms"].items():
                self.assertRegex(source, r"[一-鿿]")
                self.assertTrue(entry[locale].strip(), source)
                self.assertNotRegex(entry[locale], r"[一-鿿]", source)
            words = RESOURCES["cliches"][locale]
            self.assertEqual(len(set(words)), len(words))
            self.assertGreaterEqual(len(words), 40)
            self.assertNotRegex("".join(words), r"[一-鿿;]")

    async def test_lines_keep_their_place_and_numbers(self):
        source = "写作要求\n\n1. 短句\n2、对话多\n（3）少描写\n  - 幽默\nKeep this\n    1.5倍节奏"
        self.assertEqual(await self.text(source), [
            "Dịch 4\n\n1. Dịch 2\n2. Dịch 3\n3. Dịch 3\n  - Dịch 2\nKeep this\n    Dịch 6"])
        self.assertEqual(self.model.requests, [["写作要求", "短句", "对话多", "少描写", "幽默", "1.5倍节奏"]])
        self.assertFalse(self.model.options["think"] or self.model.options["auto_mcp"])

    async def test_headings_keep_their_numbers(self):
        source = "### 5. 模糊归因\n一、词汇\n（十二）节奏\n二十三、对话多\n- 1. 短句\n**重点**\n十分幽默"
        self.assertEqual(await self.text(source), [
            "### 5. Dịch 4\n1. Dịch 2\n12. Dịch 2\n23. Dịch 3\n- 1. Dịch 2\nDịch 6\nDịch 4"])

    async def test_known_terms_need_no_model(self):
        self.assertEqual(await self.text("甜宠", "祛Ai味", "Trinh thám", "", "从提示词工坊导入: "), ["Ngọt sủng", "Khử giọng văn AI", "Trinh thám", "", "Nhập từ Xưởng prompt"])
        self.assertEqual(self.model.requests, [])
        self.assertEqual(await self.text("从提示词工坊导入: 幽默"), ["Nhập từ Xưởng prompt: Dịch 2"])

    async def test_the_request_lists_the_terms_it_needs(self):
        await self.text("番茄小说的爽点")
        self.assertIn("Thuật ngữ: 番茄小说 = nền tảng truyện Fanqie; 爽点 = tình tiết hả hê.", self.model.prompt)
        self.assertNotIn("甜宠", self.model.prompt)
        self.assertNotIn("番茄 =", self.model.prompt)

    async def test_forbidden_words_become_phrases_of_the_language(self):
        phrases = "; ".join(RESOURCES["cliches"]["vi-VN"]) + "."
        for source, expected in (
            (f"10. 严格禁用词汇（含变体）：{WORDS}。", "10. Dịch 11: " + phrases),
            (f"禁用词：\n{WORDS}", "Dịch 4\n" + phrases),
            (f"禁用词：{WORDS}\n禁用句式：{WORDS}", f"Dịch 3: {phrases}\nDịch 4: như danh sách ở trên."),
        ):
            with self.subTest(source=source[:12]):
                (result,) = await self.translate(source)
                self.assertEqual(result, {"text": expected, "untranslated": 0, "list_replaced": True})
                self.assertNotIn("嘴角", self.model.prompt)
        for other in (f"推荐词汇：{WORDS}", "禁用词：轰、炸开", f"禁止：{WORDS}", "避免使用华丽的词语，句子要短。"):
            with self.subTest(other=other[:12]):
                self.assertFalse((await self.translate(other))[0]["list_replaced"])

    async def test_lines_that_stay_chinese_are_asked_again(self):
        model = Model(**{"短句": ["短句", "Câu ngắn"], "节奏明快": ["节奏明快", "节奏 nhanh", "节奏 nhanh"],
                          "反套路爽感": ["Phá mô-típ 爽感", "反套路爽感", "反套路爽感"], "用词简洁，不啰嗦": ["Ngắn gọn, không 啰嗦", "用词简洁", "Ngắn gọn, không 啰嗦"]})
        results = await self.translate("短句\n幽默", "节奏明快", "反套路爽感", "用词简洁，不啰嗦", model=model)
        rest = ["节奏明快", "反套路爽感", "用词简洁，不啰嗦"]
        self.assertEqual(model.requests, [["短句", "幽默", *rest], ["短句", *rest], rest])
        self.assertEqual([(r["text"], r["untranslated"]) for r in results], [
            ("Câu ngắn\nDịch 2", 0), ("节奏明快", 1), ("反套路爽感", 1), ("Ngắn gọn, không 啰嗦", 1)])  # mostly Chinese: the original stays
        model = Model(**{"不要使用“的”字": ["Không dùng chữ “的”"] * 3})
        self.assertEqual((await self.translate("不要使用“的”字", model=model))[0]["text"], "Không dùng chữ “的”")

    async def test_json_keeps_its_shape(self):
        source = '{\n  "name_cn": "毁灭者反面", // 反派\n  "tags": ["少女", "x", "问题少女"],\n  "id": 7\n}'
        model = Model(**{"问题少女": ['"cô gái" nổi loạn']})
        (text,) = await self.text(source, model=model)
        self.assertEqual(text, '{\n  "name_cn": "Dịch 5", // Dịch 2\n  "tags": ["Dịch 2", "x", "\'cô gái\' nổi loạn"],\n  "id": 7\n}')
        self.assertEqual(model.requests, [["毁灭者反面", "反派", "少女", "问题少女"]])

    async def test_repeated_instructions_are_refused(self):
        model = Model(**{"**小标题：**": ["Các dòng trên là tên, mô tả và yêu cầu của những phong cách viết truyện. " * 3, "**Tiêu đề phụ:**"]})
        self.assertEqual(await self.text("**小标题：**\n幽默", model=model), ["**Tiêu đề phụ:**\nDịch 2"])

    async def test_one_bad_answer_does_not_lose_the_rest(self):
        class Failing(Model):
            async def call_with_json_retry(self, prompt, **options):
                reply = await super().call_with_json_retry(prompt, **options)
                if "坏行" in self.requests[-1]:
                    raise ValueError("JSON 解析失败: x")
                if len(self.requests[-1]) > 10:
                    raise TruncatedReply(900)
                return reply

        results = await self.translate("\n".join(["好行"] * 20 + ["坏行"]), model=Failing())
        self.assertEqual([len(lines) for lines in self.model.requests], [20, 10, 10, 1])
        self.assertEqual(results, [{"text": "\n".join(["Dịch 2"] * 20 + ["坏行"]), "untranslated": 1, "list_replaced": False}])
        for first in ("坏行\n好行", "好行" * 200 + "坏行"):
            with self.subTest(first=first[:5]):
                with self.assertRaisesRegex(ValueError, "JSON" if "\n" in first else "x"):
                    await self.translate(first, model=Failing() if "\n" in first else SimpleNamespace(call_with_json_retry=AsyncMock(side_effect=ValueError("x"))))

    async def test_answers_are_tidied(self):
        model = Model(**{"热血": ["x"], "短句风": ["câu ngắn."], "用短句。": ["Dùng\ncâu ngắn."], "幽默": [["hài", "hước"]], "节奏": [None, "…", ""]})
        self.assertEqual(await self.text("短句风", "用短句。", "幽默", "节奏", model=model), ["Câu ngắn", "Dùng câu ngắn.", "Hài hước", "节奏"])

    async def test_long_texts_are_split(self):
        sentence = "主角的语言要有个性，" * 9 + "不要雷同。"
        await self.text(sentence * 7)
        self.assertEqual([len(lines) for lines in self.model.requests], [1, 2])
        self.assertEqual("".join(sum(self.model.requests, [])), sentence * 7)
        await self.text("\n".join(f"规则{chr(0x4e00 + i)}" for i in range(45)))
        self.assertEqual([len(lines) for lines in self.model.requests], [20, 20, 5])

    async def test_a_chinese_interface_changes_nothing(self):
        self.assertEqual(await self.text("甜宠", "1、短句", locale="zh-CN"), ["甜宠", "1、短句"])
        self.assertEqual(self.model.requests, [])


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(database.Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.ai = Model()
        self.locale = "vi-VN"
        application = FastAPI()

        @application.middleware("http")
        async def login(request, call_next):
            request.state.user_id = "u1"
            token = language.set(self.locale)
            try:
                return await call_next(request)
            finally:
                language.reset(token)

        async def session():
            async with self.sessions() as db:
                yield db

        application.include_router(writing_styles.router, prefix="/api")
        application.include_router(prompt_workshop.router, prefix="/api")
        application.dependency_overrides[database.get_db] = session
        application.dependency_overrides[get_user_ai_service] = lambda: self.ai
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def translate(self, texts, status=200):
        response = await self.client.post("/api/writing-styles/translate", json={"texts": texts})
        self.assertEqual(response.status_code, status, response.text)
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    async def test_translate(self):
        events = await self.translate(["幽默", "甜宠", "句子要短。" * 60 + "\n" + "对话要多。" * 60])
        self.assertEqual([event.get("progress") for event in events], [50, 100, None, None])
        self.assertEqual([item["text"] for item in events[2]["data"]["translations"]], ["Dịch 2", "Ngọt sủng", "Dịch 300\nDịch 300"])
        self.assertEqual(events[3], {"type": "done"})
        async with self.sessions() as db:
            self.assertEqual((await db.execute(select(WritingStyle))).all(), [], "nothing is saved")

    async def test_translate_reports_failures(self):
        cut = TruncatedReply(4096)
        self.ai = SimpleNamespace(call_with_json_retry=AsyncMock(side_effect=cut))
        self.assertEqual(await self.translate(["幽默"]), [{"type": "error", "error": str(cut), "code": 500}])
        for texts in ([], ["字" * 100001], ["字"] * 101):
            await self.translate(texts, status=422)

    async def test_import(self):
        item = {"name": "低AI风格", "description": "", "prompt_content": "短句", "id": "w1"}
        cloud = SimpleNamespace(get_item=AsyncMock(return_value={"data": item}), record_download=AsyncMock())
        translated = {"custom_name": "Phong cách ít giọng AI", "description": "Tự nhiên", "prompt_content": "Câu ngắn"}
        with patch.object(prompt_workshop, "workshop_client", cloud), patch.object(prompt_workshop, "is_workshop_server", lambda: False):
            for locale, body, description in (
                ("vi-VN", {}, "Nhập từ Xưởng prompt"),
                ("vi-VN", translated, "Nhập từ Xưởng prompt: Tự nhiên"),
                ("zh-CN", {}, "从提示词工坊导入"),
            ):
                self.locale = locale
                response = await self.client.post("/api/prompt-workshop/items/w1/import", json=body)
                self.assertEqual(response.status_code, 200, response.text)
                async with self.sessions() as db:
                    style = (await db.execute(select(WritingStyle).order_by(WritingStyle.id.desc()))).scalars().first()
                self.assertEqual((style.name, style.description, style.prompt_content), (
                    body.get("custom_name", "低AI风格"), description, body.get("prompt_content", "短句")))
        self.assertEqual(cloud.record_download.await_count, 3)


if __name__ == "__main__":
    unittest.main()
