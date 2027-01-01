"""The AI description of characters and organizations: the request, the joined answer and the API."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.database as database  # Initialize model metadata in application startup order.
from app.api import character_appearance
from app.api.settings import get_user_ai_service
from app.models.character import Character
from app.models.project import Project
from app.models.prompt_template import PromptTemplate
from app.services.appearance_service import join_features
from app.services.prompt_language import language
from app.services.token_limit import TruncatedReply

REPLY = {"build": "cao gầy", "hair": "Tóc đen dài.", "mark": "…", "eyes": None, "clothes": ["Áo lụa", "váy dài"]}


class JoinTests(unittest.TestCase):
    def join(self, reply, before=None, locale="vi-VN"):
        token = language.set(locale)
        try:
            return join_features(reply, before)
        finally:
            language.reset(token)

    def test_features_become_sentences_in_their_order(self):
        self.assertEqual(self.join(REPLY), "Cao gầy. Tóc đen dài. Áo lụa\nváy dài.")
        self.assertEqual(self.join({"build": "身材高挑", "hair": "黑色长发。"}, locale="zh-CN"), "身材高挑。黑色长发。")
        self.assertEqual(self.join({"mark": "…", "eyes": " "}, "Tóc ngắn"), "")

    def test_details_the_model_left_out_come_back(self):
        reply = {"build": "Cao 1,75 m.", "hair": "Tóc ngắn màu nâu.", "eyes": "Mắt nâu đậm, dáng mắt dài.", "clothes": "Áo sơ mi xanh nhạt."}
        self.assertEqual(self.join(reply, "Áo sơ mi xanh, tóc ngắn, đôi mắt sâu thẳm").split(". ")[0], "Đôi mắt sâu thẳm")
        joined = "Cao 1,75 m. Tóc ngắn màu nâu. Mắt nâu đậm, dáng mắt dài. Áo sơ mi xanh nhạt."
        for kept in (None, "", "áo sơ mi xanh; TÓC NGẮN", "Cao 1,75 m", joined):
            with self.subTest(kept=kept):
                self.assertEqual(self.join(reply, kept), joined)
        room = {"interior": "Không gian mở với bàn làm việc.", "light": "Ánh sáng vàng dịu."}
        self.assertTrue(self.join(room, "Không gian làm việc có ánh đèn mờ").startswith("Không gian làm việc có ánh đèn mờ. "))
        self.assertEqual(self.join({"clothes": "Áo sơ mi trắng mỏng, váy dài."}, "thường mặc áo sơ mi trắng và váy dài"), "Áo sơ mi trắng mỏng, váy dài.")
        mai = {"clothes": "Áo sơ mi trắng bó sát, váy dài.", "items": "Luôn mang theo sổ tay và bút chì.", "bearing": "Tay cầm túi vải."}
        self.assertTrue(self.join(mai, "Áo dài tay, luôn mang theo cây bút vẽ").startswith("Áo dài tay. Luôn mang theo cây bút vẽ. Áo sơ mi"))
        keys = {"items": "A ring of keys and a worn notebook."}
        self.assertEqual(self.join(keys, "always carries a ring of keys", "en-US"), "A ring of keys and a worn notebook.")
        self.assertEqual(self.join({"hair": "黑色长发"}, "黑色长发，左脸有痣", "zh-CN"), "左脸有痣。黑色长发。")


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(database.Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with self.sessions() as db:
            db.add_all([
                Project(id="p1", user_id="u1", title="Mơ {1}", genre="Tâm lý", world_location="Huế"),
                Project(id="p2", user_id="u2", title="Khác"),
                Character(id="linh", project_id="p1", name="Linh", appearance="Tóc dài"),
                Character(id="mai", project_id="p1", name="Mai", appearance="Răng khểnh"),
                Character(id="an", project_id="p1", name="An", appearance=""),
                Character(id="hoi", project_id="p1", name="Hội", is_organization=True, appearance="Nhà gỗ"),
                Character(id="xa", project_id="p2", name="Người lạ", appearance="Áo tím"),
            ])
            await db.commit()
        self.ai = SimpleNamespace(call_with_json_retry=AsyncMock(return_value=REPLY))

        application = FastAPI()

        @application.middleware("http")
        async def login(request, call_next):
            request.state.user_id = "u1"
            token = language.set("vi-VN")
            try:
                return await call_next(request)
            finally:
                language.reset(token)

        async def session():
            async with self.sessions() as db:
                yield db

        application.include_router(character_appearance.router, prefix="/api")
        application.dependency_overrides[database.get_db] = session
        application.dependency_overrides[get_user_ai_service] = lambda: self.ai
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def write(self, status=200, **body):
        response = await self.client.post("/api/characters/appearance", json={"project_id": "p1", **body})
        self.assertEqual(response.status_code, status, response.text)
        if status != 200:
            return response.json()["detail"]
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    def prompt(self):
        return self.ai.call_with_json_retry.await_args.kwargs["prompt"]

    async def test_a_character(self):
        events = await self.write(character_id="linh", name="Linh", gender="女", age="25", career="Thợ may",
                                  background="Sống\nmột mình.", appearance="Tóc đen dài, mắt nhắm một bên")
        self.assertEqual(events, [
            {"type": "result", "data": {"appearance": "Mắt nhắm một bên. Cao gầy. Tóc đen dài. Áo lụa\nváy dài."}},
            {"type": "done"},
        ])
        prompt = self.prompt()
        self.assertIn("“Mơ {1}”", prompt)
        self.assertIn("Tên: Linh\nTuổi: 25\nGiới tính: Nữ\nNghề: Thợ may\nQuá khứ: Sống một mình.\n", prompt)
        self.assertIn("\n- Tóc đen dài\n- mắt nhắm một bên\n", prompt)
        self.assertIn("\n- Mai: Răng khểnh\n", prompt)
        for absent in ("Linh: Tóc", "- An", "Nhà gỗ", "Người lạ"):  # itself, blank, a place, another user
            self.assertNotIn(absent, prompt)
        self.assertRegex(prompt, r"chẳng hạn [^,;{]+, [^,;{]+, [^,;{]+; không dùng sẹo")
        async with self.sessions() as db:
            self.assertEqual((await db.get(Character, "linh")).appearance, "Tóc dài", "only the form changes")

    async def test_an_organization(self):
        await self.write(is_organization=True, name="Hội", organization_type="Phi lợi nhuận", location="Huế", color="Tím")
        prompt = self.prompt()
        self.assertIn("Tổ chức:\nTên: Hội\nLoại tổ chức: Phi lợi nhuận\nTrụ sở:", prompt)
        self.assertIn("Trụ sở: Huế\nMàu đại diện: Tím\nMiêu tả hiện tại:\nChưa xác định\n", prompt)
        self.assertIn('"emblem"', prompt)
        self.assertNotIn("Răng khểnh", prompt)

    async def test_a_new_character_without_any_field(self):
        await self.write()
        self.assertIn("Nhân vật:\nChưa xác định\nMiêu tả hiện tại:\nChưa xác định\n", self.prompt())

    async def test_failures_reach_the_page(self):
        cut = TruncatedReply(4096)
        for error, text in ((cut, str(cut)), (ValueError("JSON 解析失败: x"), "JSON 解析失败: x"), (TimeoutError(), "TimeoutError")):
            with self.subTest(text=text):
                self.ai.call_with_json_retry.side_effect = error
                self.assertEqual(await self.write(name="Linh"), [{"type": "error", "error": text, "code": 500}])
        self.ai.call_with_json_retry = AsyncMock(return_value={"build": "…"})
        self.assertEqual((await self.write(appearance="Tóc dài"))[0]["type"], "error")

    async def test_a_project_of_someone_else(self):
        await self.write(status=404, project_id="p2")
        self.ai.call_with_json_retry.assert_not_awaited()

    async def test_a_template_of_the_user(self):
        async def use(content):
            async with self.sessions() as db:
                row = await db.get(PromptTemplate, "t") or PromptTemplate(id="t", user_id="u1", template_key="CHARACTER_APPEARANCE", template_name="Của tôi")
                row.template_content, row.is_active = content, True
                db.add(row)
                await db.commit()

        await use("Tả {details}")
        self.ai.call_with_json_retry.return_value = {"appearance": "Cao. Gầy."}
        self.assertEqual((await self.write(name="Linh"))[0]["data"], {"appearance": "Cao. Gầy."})
        self.assertEqual(self.prompt(), "Tả Tên: Linh")
        for broken in ("Tả {x}", "Tả {"):
            await use(broken)
            self.assertIn("提示词模板格式错误", await self.write(status=400, name="Linh"))


if __name__ == "__main__":
    unittest.main()
