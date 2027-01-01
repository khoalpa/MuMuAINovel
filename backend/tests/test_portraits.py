"""Pictures of characters, organizations, scenes and covers: the prompt, the background task, the API and import/export."""
import base64
import json
import math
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
from app.api import character_portraits, characters, project_covers, projects, scene_pictures
from app.models.background_task import BackgroundTask
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.outline import Outline
from app.models.project import Project
from app.models.prompt_template import PromptTemplate
from app.models.relationship import Organization, OrganizationMember
from app.models.scene_picture import ScenePicture
from app.models.settings import Settings
from app.services import background_task_service as task_module
from app.services import cover_generation_service as cover_module
from app.services import portrait_service, scene_picture_service
from app.services.cover_providers.gemini_cover_provider import GeminiCoverProvider
from app.services.cover_providers.grok_cover_provider import GrokCoverProvider
from app.services.cover_providers.local_cover_provider import UNAVAILABLE, LocalCoverProvider
from app.services.book_import_service import BookImportService
from app.services.import_export_service import ImportExportService
from app.services.project_agent_operational_tools import ProjectAgentOperationalTools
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
            return (await PromptService.build_portrait_prompt(character, style="Tranh")).split("\n\n", 1)[1]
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
        for size, ratio, shape in (((1024, 1536), "2:3", "vertical"), ((1024, 1024), "1:1", "square"),
                                   ((1248, 832), "3:2", "horizontal")):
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

    async def test_reference_pictures_in_each_format(self):
        sent = []
        data = base64.b64encode(picture()).decode()

        def answer(request):
            sent.append(request)
            return httpx.Response(200, json={
                "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": data}}]}}],
                "data": [{"b64_json": data}],
            })

        client = httpx.AsyncClient
        with patch("httpx.AsyncClient", lambda **options: client(transport=httpx.MockTransport(answer), **options)):
            for provider in (GeminiCoverProvider("k", "https://example.com"), GrokCoverProvider("k", "https://example.com"),
                             LocalCoverProvider("http://sd")):
                for references in ([b"A1"], [b"A1", b"B2"]):
                    result = await provider.generate_cover(
                        prompt="Linh", model="m", width=1248, height=832, references=references)
                    self.assertEqual(result["content"], picture())
        first, second = (base64.b64encode(item).decode() for item in (b"A1", b"B2"))
        gemini = json.loads(sent[1].content)
        self.assertEqual([part["inlineData"]["data"] for part in gemini["contents"][0]["parts"][1:]], [first, second])
        self.assertEqual(gemini["generationConfig"]["imageConfig"], {"aspectRatio": "3:2"})
        one, two = json.loads(sent[2].content), json.loads(sent[3].content)
        self.assertEqual({str(request.url) for request in sent[2:4]}, {"https://example.com/images/edits"})
        self.assertEqual((one["image"], one["aspect_ratio"]), ({"url": f"data:image/jpeg;base64,{first}"}, "3:2"))
        self.assertNotIn("images", one)
        self.assertEqual([item["url"][-4:] for item in two["images"]], [first[-4:], second[-4:]])
        self.assertIn("Picture 1 is <IMAGE_0>. Picture 2 is <IMAGE_1>.", two["prompt"])
        self.assertEqual(str(sent[5].url), "http://sd/images/edits")
        body = sent[5].read()
        self.assertEqual((body.count(b'name="image[]"'), b"A1" in body, b"B2" in body, b"1248x832" in body), (2, True, True, True))

    async def test_the_local_model_gets_what_fits_into_its_memory(self):
        sent = []

        def answer(request):
            sent.append(request)
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(picture()).decode()}]})

        client = httpx.AsyncClient
        reference = picture(size=(512, 512), kind="JPEG")
        with patch("httpx.AsyncClient", lambda **options: client(transport=httpx.MockTransport(answer), **options)):
            for count, size in ((0, (1024, 1536)), (2, (1024, 1536)), (4, (1024, 1536)), (4, (1248, 832))):
                await LocalCoverProvider("http://sd").generate_cover(
                    prompt="Linh", model="m", width=size[0], height=size[1], references=[reference] * count)
        self.assertIn(b"1024x1536", sent[0].content)
        two, cover, scene = (request.read() for request in sent[1:])
        self.assertEqual((two.count(reference), b"832x1248" in two), (2, True))
        for body, size in ((cover, b"832x1248"), (scene, b"1248x832")):
            self.assertIn(size, body)
            parts = [part.split(b"\r\n\r\n", 1)[1] for part in body.split(b"\r\n--") if b"image[]" in part]
            used = sum(math.prod(Image.open(BytesIO(part)).size) for part in parts)
            self.assertEqual(len(parts), 4)
            self.assertLess(used + 1248 * 832, 1_760_000)


class AppCase(unittest.IsolatedAsyncioTestCase):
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
        self.prompts, self.references, self.answers, self.user = [], [], [], "u1"
        self.size = (1024, 1024)

        async def engine(_):
            return self.engine

        async def paint(_, *, prompt, model, width, height, references=()):
            self.prompts.append(prompt)
            self.references.append(references)
            self.assertEqual((model, width, height), ("flux", *self.size))
            answer = self.answers.pop(0) if self.answers else picture()
            if callable(answer):
                answer = await answer()
            if isinstance(answer, Exception):
                raise answer
            return {"content": answer, "file_extension": "png", "provider": "local", "model": model}

        self.tasks = task_module.BackgroundTaskService()
        for patcher in (
            patch.object(portrait_service, "STORAGE_DIR", folder / "portraits"),
            patch.object(scene_picture_service, "STORAGE_DIR", folder / "scenes"),
            patch.object(cover_module, "GENERATED_COVER_STORAGE_DIR", folder / "covers"),
            patch.object(portrait_service, "get_engine", engine),
            patch.object(scene_picture_service, "get_engine", engine),
            patch.object(task_module, "get_engine", engine),
            patch.object(character_portraits, "background_task_service", self.tasks),
            patch.object(scene_pictures, "background_task_service", self.tasks),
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

        for module in (characters, character_portraits, scene_pictures, project_covers, projects):
            application.include_router(module.router, prefix="/api")
        application.dependency_overrides[database.get_db] = session
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def start(self, path, body, status=200):
        """Send a request that starts a task, and wait for the queue to finish it."""
        response = await self.client.post(path if path.startswith("/") else f"/api/characters/{path}", json=body)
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

    async def upload(self, key, content, status=200):
        response = await self.client.post(f"/api/characters/{key}/portrait/file", files={"file": ("a.png", content)})
        self.assertEqual(response.status_code, status, response.text)
        return response.json()


class AppTests(AppCase):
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
        self.assertEqual(await self.start("portraits/batch", {"project_id": "p1"}, 400), "没有需要绘制的图像")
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
                                 ("DELETE", "linh/portrait"), ("POST", "portraits/batch"),
                                 ("GET", "portraits/style?project_id=p1"), ("PUT", "portraits/style")):
                body = {"project_id": "p1"} if method in ("POST", "PUT") else None
                response = await self.client.request(method, f"/api/characters/{path}", json=body)
                self.assertEqual(response.status_code, status, f"{user} {method} {path}")
            await self.upload("mai", picture(), status)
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

    async def test_the_style_of_a_project(self):
        style = (await self.client.get("/api/characters/portraits/style?project_id=p1")).json()
        default = style["presets"][0]
        self.assertEqual((style["style"], default["key"]), (None, "default"))
        self.assertIn("bán tả thực", default["style"])
        self.assertEqual(len({item["style"] for item in style["presets"]}), 7)
        prompt = (await self.client.get("/api/characters/linh/portrait/prompt")).json()["prompt"]
        self.assertTrue(prompt.startswith(default["style"] + ", không có chữ"), prompt)
        await self.start("linh/portrait", {"prompt": prompt + "\nđội nón lá"})

        async def choose(text):
            response = await self.client.put("/api/characters/portraits/style", json={"project_id": "p1", "style": text})
            self.assertEqual(response.status_code, 200)
            return (await self.client.get("/api/characters/portraits/style?project_id=p1")).json()["style"]

        self.assertEqual(await choose("  Tranh màu nước "), "Tranh màu nước")
        for key, ending in (("linh", "đội nón lá"), ("hoi", "Nhà gỗ")):
            text = (await self.client.get(f"/api/characters/{key}/portrait/prompt")).json()["prompt"]
            self.assertTrue(text.startswith("Tranh màu nước, không có chữ") and text.endswith(ending), text)
        other = (await self.client.get("/api/characters/portraits/style?project_id=p2")).json()
        self.assertIsNone(other["style"], "only this project changes")
        self.assertIsNone(await choose(" "))
        self.assertTrue((await self.row(Character, "linh")).avatar_prompt.startswith(default["style"]))

    async def test_uploaded_pictures(self):
        photo = Image.new("RGB", (1200, 600), "red")
        exif = Image.Exif()
        exif[274] = 6  # taken with the phone held upright
        buffer = BytesIO()
        photo.save(buffer, "JPEG", exif=exif)
        await self.upload("linh", buffer.getvalue())
        linh = (await self.client.get("/api/characters/linh")).json()
        self.assertTrue(linh["avatar_uploaded"])
        with Image.open(BytesIO((await self.client.get(linh["avatar_url"])).content)) as image:
            self.assertEqual(image.size, (512, 1024))

        for content, reason in ((b"GIF89a", "无法读取图像"), (b"<svg/>", "无法读取图像"), (b"", "无法读取图像")):
            self.assertIn(reason, (await self.upload("linh", content, 400))["detail"])
        with patch.object(character_portraits, "MAX_UPLOAD", 10):
            await self.upload("linh", picture(), 413)
        self.assertEqual((await self.row(Character, "linh")).avatar_url, linh["avatar_url"], "the old one stays")

        # Drawing on request replaces it, deleting forgets it.
        await self.start("linh/portrait", {})
        self.assertFalse((await self.row(Character, "linh")).avatar_uploaded)
        await self.upload("linh", picture())
        await self.client.delete("/api/characters/linh/portrait")
        self.assertFalse((await self.row(Character, "linh")).avatar_uploaded)

    async def test_redrawing_keeps_uploaded_and_linked_pictures(self):
        body = {"project_id": "p1", "redraw": True}
        self.assertEqual(await self.start("portraits/batch", body, 400), "没有需要绘制的图像")
        await self.upload("linh", picture())
        await self.start("mai/portrait", {})
        await self.start("hoi/portrait", {})
        before = {key: (await self.row(Character, key)).avatar_url for key in ("linh", "tu", "mai", "hoi")}

        async def upload_both():  # while the first picture of the batch is being drawn
            await self.upload("mai", picture())
            await self.upload("hoi", picture())
            return picture()

        self.prompts, self.answers = [], [upload_both]
        task = await self.start("portraits/batch", body)
        self.assertEqual((task.status, task.status_message, len(self.prompts)), ("completed", "已绘制 0 张图像", 1))
        after = {key: await self.row(Character, key) for key in before}
        self.assertEqual([key for key in before if after[key].avatar_url == before[key]], ["linh", "tu"])
        self.assertTrue(after["mai"].avatar_uploaded and after["hoi"].avatar_uploaded)

        await self.start("hoi/portrait", {})
        self.assertEqual((await self.start("portraits/batch", body)).status_message, "已绘制 1 张图像")


class SceneTests(AppCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.size = (1248, 832)
        plan = {"scenes": [{"location": "Bến sông.", "characters": ["Linh", "Mai"], "purpose": "chia tay"}, {"location": ""}, 5]}
        async with self.sessions() as db:
            db.add_all([
                Outline(id="o1", project_id="p1", title="Một", order_index=1, structure=json.dumps({"scenes": ["Linh thả đèn", " "]})),
                Outline(id="o2", project_id="p1", title="Hai", order_index=9, structure="không phải JSON"),
                Chapter(id="c1", project_id="p1", title="Chương một", chapter_number=1),
                Chapter(id="c2", project_id="p1", title="Chương hai", chapter_number=2, outline_id="o1", expansion_plan=json.dumps(plan)),
                Chapter(id="c3", project_id="p1", title="Chương ba", chapter_number=3, outline_id="o2"),
                Chapter(id="other", project_id="p2", title="Truyện khác", chapter_number=1),
            ])
            await db.commit()

    async def scenes(self, project="p1"):
        return (await self.client.get(f"/api/scene-pictures?project_id={project}")).json()

    async def draw(self, text="Linh thả đèn", people=(), chapter="c1", status=200):
        return await self.start("/api/scene-pictures", {
            "project_id": "p1", "chapter_id": chapter, "character_ids": list(people), "description": text}, status)

    def scene_files(self):
        return sorted(path.stem for path in scene_picture_service.STORAGE_DIR.rglob("*.*"))

    async def test_scenes_come_from_the_plan_or_the_outline(self):
        for chapter, expected in (("c1", ["Linh thả đèn"]), ("c2", ["Bến sông. Linh, Mai. chia tay", "5"]), ("c3", []), ("other", [])):
            response = await self.client.get(f"/api/scene-pictures/suggestions?chapter_id={chapter}")
            self.assertEqual((response.status_code, response.json()), (200, expected), chapter)

    async def test_drawing_a_scene(self):
        await self.upload("linh", picture(size=(900, 900)))
        await self.upload("hoi", picture(size=(300, 200)))
        self.answers = [picture(size=(1248, 832))]
        # Mai has no picture, Tú one at another address: both are described.
        task = await self.draw("  Linh thả đèn {1} ", ["hoi", "mai", "linh", "tu"])
        self.assertEqual((task.status, task.status_message), ("completed", "场景图像已绘制"))
        prompt = self.prompts[0]
        self.assertIn("bán tả thực", prompt)
        self.assertIn("Ảnh 1 là Linh. Ảnh 2 là nơi hoạt động của Hội. Giữ nguyên khuôn mặt, kiểu tóc, màu da và trang phục của Linh.\nMai: ", prompt)
        self.assertIn("\nMai: Cầm bút\nTú: Tóc ngắn\n\nLinh thả đèn {1}", prompt)
        sizes = [Image.open(BytesIO(item)).size for item in self.references[0]]
        self.assertEqual(sizes, [(512, 512), (300, 200)])

        scene, = await self.scenes()
        self.assertEqual((scene["chapter_id"], scene["character_ids"], scene["description"]),
                         ("c1", ["linh", "mai", "tu", "hoi"], "Linh thả đèn {1}"))
        response = await self.client.get(scene["url"])
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (1248, 832)))
        self.assertIn("private", response.headers["cache-control"])

        # Without characters there is nothing to keep, and the newest picture comes first.
        await self.draw("Bến sông", chapter=None)
        self.assertNotIn("Giữ nguyên", self.prompts[1])
        self.assertNotIn("\n\n\n", self.prompts[1])
        self.assertEqual([item["description"] for item in await self.scenes()], ["Bến sông", "Linh thả đèn {1}"])
        self.assertEqual((await self.client.delete(f"/api/scene-pictures/{scene['id']}")).status_code, 200)
        self.assertEqual(self.scene_files(), [item["id"] for item in await self.scenes()])

    async def test_wrong_requests(self):
        for people, chapter, text, status in (
            (["linh", "gone"], "c1", "x", 404), (["linh"], "other", "x", 404), ([], "gone", "x", 404), ([], "c1", "  ", 400),
        ):
            await self.draw(text, people, chapter, status)
        for body in ({"description": ""}, {"description": "x" * 2001}, {"description": "x", "character_ids": list("abcde")}):
            response = await self.client.post("/api/scene-pictures", json={"project_id": "p1", **body})
            self.assertEqual(response.status_code, 422)
        self.assertEqual((self.prompts, await self.scenes()), ([], []))

    async def test_failures_and_deletions_leave_nothing_behind(self):
        self.answers = [HTTPException(503, UNAVAILABLE), b"not a picture"]
        for reason in (UNAVAILABLE, "cannot identify"):
            task = await self.draw()
            self.assertEqual(task.status, "failed")
            self.assertIn(reason, task.error_message)
        self.assertEqual((self.scene_files(), await self.scenes()), ([], []))

        async def delete_project():
            self.assertEqual((await self.client.delete("/api/projects/p1")).status_code, 200)
            return picture()

        await self.draw()
        self.assertEqual(len(self.scene_files()), 1)
        self.answers = [delete_project]
        await self.draw()
        self.assertEqual(self.scene_files(), [])
        async with self.sessions() as db:
            self.assertIsNone((await db.execute(ScenePicture.__table__.select())).first())

    async def test_importing_a_book_over_a_project_removes_its_scenes(self):
        await self.upload("linh", picture())
        await self.draw()
        async with self.sessions() as db:
            await BookImportService()._clear_project_data(db=db, project_id="p1")
            await db.rollback()
        self.assertEqual((len(self.scene_files()), len(await self.scenes()), self.files()), (1, 1, ["linh.jpg"]))
        async with self.sessions() as db:
            await BookImportService()._clear_project_data(db=db, project_id="p1")
            await db.commit()
        self.assertEqual((self.scene_files(), await self.scenes(), self.files()), ([], [], []))

    async def test_a_scene_outlives_its_chapter(self):
        async def delete_chapter():
            async with self.sessions() as db:
                await db.delete(await db.get(Chapter, "c1"))
                await db.commit()
            return picture()

        self.answers = [delete_chapter]
        self.assertEqual((await self.draw()).status, "completed")
        scene, = await self.scenes()
        self.assertIsNone(scene["chapter_id"])

    async def test_other_users_see_nothing(self):
        await self.draw()
        scene, = await self.scenes()
        for user, status in (("u2", 404), (None, 401)):
            self.user = user
            for method, path in (("GET", "?project_id=p1"), ("GET", "/suggestions?chapter_id=c1"), ("POST", ""),
                                 ("GET", f"/{scene['id']}/image"), ("DELETE", f"/{scene['id']}")):
                body = {"project_id": "p1", "description": "x"} if method == "POST" else None
                response = await self.client.request(method, f"/api/scene-pictures{path}", json=body)
                self.assertEqual(response.status_code, status, f"{user} {method} {path}")
        self.assertEqual(len(self.scene_files()), 1)

    async def test_export_and_import_of_a_project(self):
        await self.upload("linh", picture())
        await self.client.put("/api/characters/portraits/style", json={"project_id": "p1", "style": "Tranh màu nước"})
        await self.draw("Một", ["linh"], "c2")
        await self.draw("Hai", chapter=None)
        response = await self.client.post("/api/projects/p1/export-data", json={})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual([item["description"] for item in data["scene_pictures"]], ["Một", "Hai"])
        data["scene_pictures"].append({"description": "Hỏng", "image": "AAAA"})
        response = await self.client.post(
            "/api/projects/import", files={"file": ("a.json", json.dumps(data).encode(), "application/json")})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertIn("1 张场景图像无法读取，已忽略", result["warnings"])
        copy = result["project_id"]
        self.assertEqual((await self.row(Project, copy)).picture_style, "Tranh màu nước")
        newest, oldest = await self.scenes(copy)
        self.assertEqual((newest["description"], newest["chapter_id"], newest["character_ids"]), ("Hai", None, []))
        chapter = await self.row(Chapter, oldest["chapter_id"])
        person, = oldest["character_ids"]
        person = await self.row(Character, person)
        self.assertEqual((chapter.project_id, chapter.title), (copy, "Chương hai"))
        self.assertEqual((person.project_id, person.name, person.avatar_uploaded), (copy, "Linh", True))
        self.assertEqual((await self.client.get(oldest["url"])).status_code, 200)


class CoverTests(AppCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.size = (1024, 1536)
        async with self.sessions() as db:
            book = await db.get(Project, "p1")
            book.description, book.theme = "Linh tìm lại ánh đèn.", "Ký ức."
            (await db.get(Character, "linh")).role_type = "protagonist"
            db.add_all([
                Character(id="an", project_id="p2", name="An", appearance="Gầy"),
                Character(id="xuong", project_id="p1", name="Xưởng Đèn", is_organization=True, appearance="Xưởng tre"),
                Organization(id="o1", character_id="hoi", project_id="p1", power_level=10),
                Organization(id="o2", character_id="xuong", project_id="p1", power_level=90),
                OrganizationMember(organization_id="o1", character_id="linh", position="Thợ", rank=5),
                OrganizationMember(organization_id="o2", character_id="linh", position="Học việc", rank=9, status="retired"),
                OrganizationMember(organization_id="o2", character_id="tu", position="Chủ", rank=9),
            ])
            await db.commit()

    async def draft(self, status=200, project="p1", **body):
        response = await self.client.post(f"/api/projects/{project}/cover/prompt", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def generate(self, status=200, **body):
        response = await self.client.post("/api/projects/p1/cover/generate", json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def change(self, model, key, **values):
        async with self.sessions() as db:
            row = await db.get(model, key)
            for name, value in values.items():
                setattr(row, name, value)
            await db.commit()

    async def test_the_cover_shows_the_protagonist_at_the_place_of_their_organization(self):
        await self.upload("linh", picture(size=(900, 900)))
        await self.upload("hoi", picture(size=(300, 200)))
        draft = await self.draft()
        self.assertEqual((draft["character_ids"], draft["app_sets_title"]), (["linh", "hoi"], True))
        self.assertEqual(draft["prompt"], draft["default_prompt"])
        self.assertTrue(draft["people"].startswith(
            "Ảnh 1 là Linh. Ảnh 2 là nơi hoạt động của Hội. Giữ nguyên khuôn mặt, kiểu tóc, màu da và trang phục của Linh."))
        self.assertIn(f"Linh tìm lại ánh đèn.\n\n{draft['people']}\n\n", draft["prompt"])
        self.assertIn("gợi Ký ức. Chỉ", draft["prompt"])
        self.assertTrue(draft["prompt"].startswith("Tranh vẽ điện ảnh, khổ dọc"))
        self.assertEqual(self.prompts, [], "nothing may be drawn before the user confirms")

        self.answers = [picture(size=(1024, 1536))]
        await self.generate(prompt=draft["prompt"], character_ids=draft["character_ids"])
        self.assertEqual(self.prompts, [draft["prompt"]])
        self.assertEqual([Image.open(BytesIO(item)).size for item in self.references[0]], [(512, 512), (300, 200)])
        book = await self.row(Project, "p1")
        self.assertEqual((book.cover_status, book.cover_prompt), ("ready", draft["prompt"]))

        # The style of the project, and everybody the blurb names. "Tú" is not in "Túi".
        await self.change(Project, "p1", cover_request=None, picture_style="Tranh màu nước.", description="Mai giữ Túi của Xưởng Đèn.")
        draft = await self.draft()
        self.assertEqual(draft["character_ids"], ["linh", "mai", "xuong"])
        self.assertTrue(draft["prompt"].startswith("Tranh màu nước, khổ dọc"))
        self.assertIn("Trong khung cảnh có đúng 2 người ở cạnh nhau: Linh, Mai.", draft["people"])
        self.assertIn("\nMai: Cầm bút\nXưởng Đèn: Xưởng tre", draft["people"])
        await self.change(Project, "p1", description="Mai và Tú đi xa.")
        self.assertEqual(len((await self.draft())["character_ids"]), 3)

    async def test_projects_without_a_protagonist_or_characters(self):
        draft = await self.draft(project="p2")
        self.assertEqual(draft["character_ids"], ["an"])
        self.assertNotIn("未", draft["prompt"])
        await self.client.delete("/api/characters/an")
        draft = await self.draft(project="p2")
        self.assertEqual((draft["character_ids"], draft["people"]), ([], ""))
        self.assertNotIn("\n\n\n", draft["prompt"])

    async def test_choosing_others_keeps_the_changes_of_the_user(self):
        first = await self.draft()
        mine = first["prompt"].replace("Ánh sáng giàu không khí", "Trời mưa đêm")
        second = await self.draft(character_ids=["mai", "tu"], prompt=mine, people=first["people"])
        self.assertEqual(second["character_ids"], ["mai", "tu"])
        self.assertIn("Trời mưa đêm", second["prompt"])
        self.assertNotIn("Linh:", second["prompt"])
        self.assertEqual(second["prompt"], second["default_prompt"].replace("Ánh sáng giàu không khí", "Trời mưa đêm"))

        # Nobody, and somebody again.
        nobody = await self.draft(character_ids=[], prompt=second["prompt"], people=second["people"])
        self.assertEqual(nobody["people"], "")
        self.assertNotIn("Mai", nobody["prompt"])
        again = await self.draft(character_ids=["mai"], prompt=nobody["prompt"], people="")
        self.assertIn("Mai: Cầm bút", again["prompt"])
        # A part the user wrote anew is left alone.
        own = await self.draft(character_ids=["tu"], prompt="Mai đội nón lá", people=first["people"])
        self.assertEqual(own["prompt"], "Mai đội nón lá")

    async def test_the_next_cover_continues_from_the_last_one(self):
        first = await self.draft(character_ids=["mai"])
        await self.generate(prompt=first["prompt"], character_ids=["mai"])
        await self.change(Character, "mai", appearance="Cầm cọ")
        draft = await self.draft()
        self.assertEqual(draft["character_ids"], ["mai"])
        self.assertIn("Mai: Cầm cọ", draft["prompt"], "an unchanged prompt must follow the character")

        await self.generate(prompt=draft["prompt"] + " Trời mưa.", character_ids=["mai"])
        await self.upload("mai", picture())
        draft = await self.draft()
        self.assertTrue(draft["prompt"].endswith(" Trời mưa."))
        self.assertIn("Ảnh 1 là Mai.", draft["prompt"])
        self.assertNotIn("Cầm cọ", draft["prompt"])
        # The assistant gives no prompt and draws what it showed.
        await self.generate()
        self.assertEqual((self.prompts[-1], len(self.references[-1])), (draft["prompt"], 1))

        await self.client.delete("/api/characters/mai")
        draft = await self.draft()
        self.assertEqual((draft["character_ids"], draft["prompt"]), (["linh", "hoi"], draft["default_prompt"]))
        await self.generate(prompt="Bến sông", character_ids=[])
        self.assertEqual(self.references[-1], [])
        draft = await self.draft()
        self.assertEqual((draft["character_ids"], draft["prompt"]), ([], "Bến sông"))

    async def test_a_failed_cover_keeps_what_was_confirmed(self):
        self.answers = [HTTPException(status_code=503, detail=UNAVAILABLE)]
        await self.generate(503, prompt="Linh dưới mưa", character_ids=["linh"])
        self.assertEqual((await self.row(Project, "p1")).cover_error, UNAVAILABLE)
        self.assertEqual((await self.draft())["prompt"], "Linh dưới mưa")

    async def test_templates_of_the_user(self):
        async def template(text):
            async with self.sessions() as db:
                db.add(PromptTemplate(user_id="u1", template_key="NOVEL_COVER_ART_PROMPT_TEMPLATE", template_name="x",
                                      template_content=text, is_active=True))
                await db.commit()

        await template("Bìa: {description}")  # written before characters were supported
        draft = await self.draft(character_ids=["mai"])
        self.assertEqual(draft["prompt"], "Bìa: Linh tìm lại ánh đèn.\n\nMai: Cầm bút")
        async with self.sessions() as db:
            await db.execute(PromptTemplate.__table__.update().values(template_content="{hỏng}"))
            await db.commit()
        self.assertIn("提示词模板格式错误", (await self.draft(400))["detail"])

    async def test_wrong_requests(self):
        self.assertEqual((await self.draft(404, character_ids=["an"]))["detail"], "角色不存在")
        await self.draft(422, character_ids=["linh"] * 5)
        await self.generate(404, character_ids=["an"], prompt="An")
        self.user = "u2"
        await self.draft(404)
        await self.generate(404)
        self.user = "u1"
        await self.change(Settings, (await self.settings_id()), cover_enabled=False)
        self.assertIn("未启用", (await self.draft(400))["detail"])
        self.assertEqual((self.prompts, (await self.row(Project, "p1")).cover_status), ([], "none"))

    async def settings_id(self):
        async with self.sessions() as db:
            return await db.scalar(Settings.__table__.select().where(Settings.user_id == "u1").with_only_columns(Settings.id))

    async def test_the_assistant_shows_the_prompt_before_it_draws(self):
        await self.upload("linh", picture())
        token = language.set("vi-VN")
        try:
            async with self.sessions() as db:
                tools = ProjectAgentOperationalTools(await db.get(Project, "p1"), db)
                preview = await tools.preview("manage_project_cover", {"action": "generate"})
                shown = preview["changes"]["prompt"]["after"]
                self.assertEqual((shown, self.prompts), ((await self.draft())["prompt"], []))
                await tools.execute("manage_project_cover", {"action": "generate"})
                self.assertEqual((self.prompts, len(self.references[0])), ([shown], 1))
                await tools.execute("manage_project_cover", {"action": "clear"})
                await db.commit()
        finally:
            language.reset(token)
        book = await self.row(Project, "p1")
        self.assertEqual((book.cover_status, book.cover_prompt, book.cover_request), ("none", None, None))


if __name__ == "__main__":
    unittest.main()
