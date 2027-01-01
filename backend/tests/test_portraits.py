"""Pictures of characters and organizations: the prompt, the background task, the API and import/export."""
import base64
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI, HTTPException
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.database as database  # Initialize model metadata in application startup order.
from app.api import character_portraits, characters, projects
from app.models.background_task import BackgroundTask
from app.models.character import Character
from app.models.project import Project
from app.models.settings import Settings
from app.services import background_task_service as task_module
from app.services import cover_generation_service as cover_module
from app.services import portrait_service
from app.services.cover_providers.gemini_cover_provider import GeminiCoverProvider
from app.services.cover_providers.grok_cover_provider import GrokCoverProvider
from app.services.cover_providers.local_cover_provider import UNAVAILABLE, LocalCoverProvider
from app.services.import_export_service import ImportExportService
from app.services.prompt_language import language
from app.services.prompt_service import PromptService


def picture(color=(10, 120, 200), size=(1024, 1024), kind="PNG"):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, kind)
    return buffer.getvalue()


def person(**values):
    return SimpleNamespace(**{
        "is_organization": False, "age": None, "gender": None, "appearance": None, "personality": None,
        "background": None, "organization_type": None, "organization_purpose": None, **values,
    })


class PromptTests(unittest.IsolatedAsyncioTestCase):
    async def description(self, character, locale="vi-VN"):
        token = language.set(locale)
        try:
            return (await PromptService.build_portrait_prompt(character)).split("\n\n", 1)[1]
        finally:
            language.reset(token)

    async def test_fields_of_a_character(self):
        linh = person(age="25", gender="女", appearance=" Tóc đen dài, da ngăm ", personality="Trầm lặng")
        self.assertEqual(await self.description(linh), "Nữ, 25 tuổi\nTóc đen dài, da ngăm\nThần thái: Trầm lặng")
        self.assertEqual(await self.description(linh, "en-US"),
                         "Female, 25 years old\nTóc đen dài, da ngăm\nDemeanor: Trầm lặng")
        self.assertEqual(await self.description(linh, "zh-CN"), "女, 25岁\nTóc đen dài, da ngăm\n神态：Trầm lặng")
        # Written by the model or the user, not one of the stored codes.
        self.assertEqual(await self.description(person(age="khoảng 30", gender="Nam", appearance="Gầy")), "Nam, khoảng 30\nGầy")

    async def test_missing_fields_leave_no_empty_labels(self):
        self.assertEqual(await self.description(person(appearance="Tóc ngắn", gender="其他")), "Tóc ngắn")
        self.assertEqual(await self.description(person(background="Người gác đèn")), "Người gác đèn")
        self.assertEqual(await self.description(person()), "")

    async def test_organizations_show_a_place(self):
        hall = person(is_organization=True, appearance="Nhà gỗ ven sông", organization_type="Hội")
        self.assertEqual(await self.description(hall), "Nhà gỗ ven sông")
        hall.appearance = None
        hall.organization_purpose = "Giữ nghề đèn lồng"
        self.assertEqual(await self.description(hall), "Hội\nGiữ nghề đèn lồng")


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def test_grok_asks_for_the_right_shape(self):
        for size, ratio, shape in (((1024, 1536), "2:3", "vertical"), ((1024, 1024), "1:1", "square")):
            width, height = size
            self.assertEqual(GrokCoverProvider._get_aspect_ratio(width=width, height=height), ratio)
            self.assertIn(shape, GrokCoverProvider._adapt_prompt(prompt="x", width=width, height=height))

    async def test_gemini_is_not_asked_for_a_cover(self):
        sent = []

        def answer(request):
            sent.append(request.content.decode())
            data = {"mimeType": "image/png", "data": base64.b64encode(picture()).decode()}
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": data}]}}]})

        client = httpx.AsyncClient
        with patch("httpx.AsyncClient", lambda **options: client(transport=httpx.MockTransport(answer), **options)):
            await GeminiCoverProvider("k", "https://example.com").generate_cover(
                prompt="Linh", model="m", width=1024, height=1024)
        self.assertNotIn("cover", sent[0])
        self.assertIn("1024x1024", sent[0])


class AppTests(unittest.IsolatedAsyncioTestCase):
    """The real API, task and database, with only the image model replaced."""

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        folder = Path(self.folder.name)
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{folder / 'test.db'}")
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as connection:
            await connection.run_sync(database.Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.prompts, self.answers, self.user = [], [], "u1"

        async def engine(_):
            return self.engine

        async def paint(_, *, prompt, model, width, height):
            self.prompts.append(prompt)
            self.assertEqual((model, width, height), ("flux", 1024, 1024))
            answer = self.answers.pop(0) if self.answers else picture()
            if callable(answer):
                answer = await answer()
            if isinstance(answer, Exception):
                raise answer
            return {"content": answer}

        self.tasks = task_module.BackgroundTaskService()
        for patcher in (
            patch.object(portrait_service, "STORAGE_DIR", folder / "portraits"),
            patch.object(portrait_service, "get_engine", engine),
            patch.object(task_module, "get_engine", engine),
            patch.object(character_portraits, "background_task_service", self.tasks),
            patch.object(cover_module, "validate_ai_http_url", lambda url: url),
            patch.object(LocalCoverProvider, "generate_cover", paint),
            patch.object(projects.memory_service, "delete_project_memories", AsyncMock()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        async with self.sessions() as db:
            db.add_all([
                Project(id="p1", user_id="u1", title="Truyện", genre="Kỳ ảo"),
                Project(id="p2", user_id="u1", title="Truyện khác"),
                Settings(user_id="u1", cover_enabled=True, cover_api_provider="local", cover_image_model="flux"),
                Settings(user_id="u2", cover_enabled=True, cover_api_provider="local", cover_image_model="flux"),
                Character(id="linh", project_id="p1", name="Linh", age="25", gender="女", appearance="Tóc dài"),
                Character(id="tu", project_id="p1", name="Tú", appearance="Tóc ngắn", avatar_url="https://example.com/tu.png"),
                Character(id="mai", project_id="p1", name="Mai", appearance="Cầm bút", avatar_url=""),
                Character(id="hoi", project_id="p1", name="Hội", is_organization=True, appearance="Nhà gỗ"),
            ])
            await db.commit()

        application = FastAPI()

        @application.middleware("http")
        async def login(request, call_next):
            request.state.user_id = self.user
            token = language.set("vi-VN")
            try:
                return await call_next(request)
            finally:
                language.reset(token)

        async def session():
            async with self.sessions() as db:
                yield db

        for module in (characters, character_portraits, projects):
            application.include_router(module.router, prefix="/api")
        application.dependency_overrides[database.get_db] = session
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def start(self, path, body, status=200):
        """Send a request that starts a task, and wait for the queue to finish it."""
        response = await self.client.post(f"/api/characters/{path}", json=body)
        self.assertEqual(response.status_code, status, response.text)
        if status != 200:
            return response.json()["detail"]
        await self.tasks._user_queues["u1"].join()
        return await self.row(BackgroundTask, response.json()["task_id"])

    async def row(self, model, key):
        async with self.sessions() as db:
            return await db.get(model, key)

    def files(self):
        return sorted(path.name for path in portrait_service.STORAGE_DIR.glob("*"))

    async def test_drawing_one_picture(self):
        default = (await self.client.get("/api/characters/linh/portrait/prompt")).json()
        self.assertEqual(default["prompt"], default["default_prompt"])
        self.assertIn("Nữ, 25 tuổi\nTóc dài", default["prompt"])
        self.assertEqual((await self.client.get("/api/characters/linh/portrait")).status_code, 404)

        self.answers = [picture(size=(1400, 2100), kind="WEBP")]
        task = await self.start("linh/portrait", {"prompt": default["prompt"]})
        self.assertEqual((task.status, task.status_message), ("completed", "已绘制 1 张图像"))
        linh = await self.row(Character, "linh")
        self.assertIsNone(linh.avatar_prompt, "an unchanged prompt must keep following the fields")
        response = await self.client.get(linh.avatar_url)
        self.assertEqual((response.status_code, response.headers["content-type"]), (200, "image/jpeg"))
        self.assertIn("private", response.headers["cache-control"])
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual((image.format, max(image.size)), ("JPEG", 1024))

        # A changed prompt is kept, also for the next picture, and a new picture gets a new address.
        await self.start("linh/portrait", {"prompt": "Linh đội nón lá"})
        again = await self.row(Character, "linh")
        self.assertNotEqual(again.avatar_url, linh.avatar_url)
        self.assertEqual((await self.client.get("/api/characters/linh/portrait/prompt")).json(),
                         {"prompt": "Linh đội nón lá", "default_prompt": default["prompt"]})
        await self.start("linh/portrait", {})
        self.assertEqual(self.prompts, [default["prompt"], "Linh đội nón lá", "Linh đội nón lá"])

        self.assertEqual((await self.client.delete("/api/characters/linh/portrait")).status_code, 200)
        linh = await self.row(Character, "linh")
        self.assertEqual((linh.avatar_url, linh.avatar_prompt, self.files()), (None, None, []))

    async def test_a_batch_draws_only_what_is_missing(self):
        task = await self.start("portraits/batch", {"project_id": "p1"})
        self.assertEqual((task.status, task.status_message), ("completed", "已绘制 3 张图像"))
        self.assertEqual(self.files(), ["hoi.jpg", "linh.jpg", "mai.jpg"])
        self.assertIn("vắng người", self.prompts[2], "organizations come last and show a place")
        self.assertEqual((await self.row(Character, "tu")).avatar_url, "https://example.com/tu.png")
        self.assertEqual(await self.start("portraits/batch", {"project_id": "p1"}, 400), "所有角色和组织都已有图像")
        # Queued before the pictures existed: nothing is drawn twice.
        await portrait_service.draw_pictures(task.id, "u1", ["linh", "gone"], missing_only=True)
        self.assertEqual(len(self.prompts), 3)

    async def test_one_refused_picture_does_not_stop_the_others(self):
        request = httpx.Request("POST", "http://x")
        refused = httpx.HTTPStatusError("x", request=request, response=httpx.Response(
            400, request=request, json={"error": {"message": "content policy"}}))
        self.answers = [refused, b"not a picture"]
        task = await self.start("portraits/batch", {"project_id": "p1"})
        self.assertEqual((task.status, task.status_message), ("completed", "已绘制 1 张图像，2 张失败（content policy）"))
        self.assertEqual(self.files(), ["hoi.jpg"])

    async def test_a_stopped_service_ends_the_batch(self):
        for error, reason in ((HTTPException(503, UNAVAILABLE), UNAVAILABLE), (httpx.ReadTimeout(""), "ReadTimeout")):
            self.prompts, self.answers = [], [error]
            task = await self.start("portraits/batch", {"project_id": "p1"})
            self.assertEqual((task.status, task.error_message, len(self.prompts)), ("failed", reason, 1))

    async def test_what_happens_while_the_model_draws(self):
        async def delete_linh():
            self.assertEqual((await self.client.delete("/api/characters/linh")).status_code, 200)
            return picture()

        await_cancel = {}

        async def cancel():
            async with self.sessions() as db:
                self.assertTrue(await self.tasks.cancel_task(await_cancel["id"], "u1", db))
            return picture()

        self.answers = [delete_linh]
        await self.start("linh/portrait", {})
        self.assertEqual(self.files(), [], "a deleted character leaves no file behind")

        self.answers = [cancel]
        create = self.tasks.create_task

        async def remember(**values):
            task = await create(**values)
            await_cancel["id"] = task.id
            return task

        with patch.object(self.tasks, "create_task", remember):
            task = await self.start("portraits/batch", {"project_id": "p1"})
        self.assertEqual((task.status, self.files(), len(self.prompts)), ("cancelled", [], 2))

    async def test_wrong_settings_and_templates_are_reported_at_once(self):
        async with self.sessions() as db:
            (await db.get(Character, "linh")).appearance = "{x}"
            db.add(Settings(user_id="u3", cover_enabled=False))
            db.add(Project(id="p3", user_id="u3", title="Chưa bật"))
            db.add(Character(id="lan", project_id="p3", name="Lan"))
            await db.commit()
        self.assertIn("{x}", (await self.client.get("/api/characters/linh/portrait/prompt")).json()["prompt"])
        with patch.object(PromptService, "get_template", AsyncMock(return_value="{unknown}")):
            response = await self.client.get("/api/characters/linh/portrait/prompt")
        self.assertEqual(response.status_code, 400)
        self.user = "u3"
        self.assertIn("未启用", await self.start("lan/portrait", {}, 400))

    async def test_other_users_see_nothing(self):
        await self.start("linh/portrait", {})
        for user, status in (("u2", 404), (None, 401)):
            self.user = user
            for method, path in (("GET", "linh/portrait"), ("GET", "linh/portrait/prompt"), ("POST", "linh/portrait"),
                                 ("DELETE", "linh/portrait"), ("POST", "portraits/batch")):
                body = {"project_id": "p1"} if method == "POST" else None
                response = await self.client.request(method, f"/api/characters/{path}", json=body)
                self.assertEqual(response.status_code, status, f"{user} {method} {path}")
        self.assertEqual(self.files(), ["linh.jpg"])

    async def test_deleting_removes_the_files(self):
        await self.start("portraits/batch", {"project_id": "p1"})
        await self.client.delete("/api/characters/mai")
        self.assertEqual(self.files(), ["hoi.jpg", "linh.jpg"])
        response = await self.client.delete("/api/projects/p1")
        self.assertEqual((response.status_code, self.files()), (200, []))

    async def test_export_files_carry_the_picture(self):
        await self.start("linh/portrait", {})
        async with self.sessions() as db:
            data = await ImportExportService.export_characters(["linh", "tu", "mai"], db)
            by_name = {item["name"]: item for item in data["data"]}
            self.assertIsNone(by_name["Linh"].get("avatar_url"))
            self.assertEqual(by_name["Tú"]["avatar_url"], "https://example.com/tu.png")
            by_name["Mai"]["avatar_image"] = "AAAA"
            result = await ImportExportService.import_characters(data, "p2", "u1", db)
            await db.commit()
            self.assertEqual(result["warnings"], ["角色'Mai'的图像无法读取，已忽略"])
            whole = [item.model_dump() for item in await ImportExportService._export_characters("p2", db)]
            self.assertEqual({item["name"] for item in whole if item["avatar_image"]}, {"Linh"})
            copies = await ImportExportService._import_characters("p3", whole, db)
            await db.commit()
            copy = await db.get(Character, copies["Linh"])
        self.assertTrue(copy.avatar_url.startswith(f"/api/characters/{copy.id}/portrait?v="))
        self.assertEqual(len(self.files()), 3)
        self.assertEqual((await self.row(Character, copies["Tú"])).avatar_url, "https://example.com/tu.png")


if __name__ == "__main__":
    unittest.main()
