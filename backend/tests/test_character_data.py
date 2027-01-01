import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database  # Initialize model metadata in application startup order.
from app.api import characters, wizard_stream
from app.models.character import Character
from app.models.project import Project
from app.schemas.character import CharacterGenerateRequest
from app.services.ai_service import AIService
from app.services.auto_character_service import AutoCharacterService
from app.services.book_import_service import BookImportService
from app.services.character_data import fill_missing_details, identity, incomplete
from app.services.prompt_language import catalog, language
from app.utils.sse_response import HEARTBEAT, heartbeats_until_done

PROSE = {"personality": "Trầm lặng.", "background": "Sống một mình.", "appearance": "Tóc dài."}


def person(name, **details):
    return {"name": name, "is_organization": False, "role_type": "supporting", **PROSE, **details}


def fake_ai(reply=None, stream="", error=None):
    """An AI service that streams one reply and answers the follow-up request with another."""
    async def generate_text_stream(**_):
        yield stream
    return SimpleNamespace(
        generate_text_stream=generate_text_stream,
        _clean_json_response=AIService._clean_json_response,
        default_model="m",
        call_with_json_retry=AsyncMock(return_value=reply, side_effect=error),
    )


class CharacterDataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        token = language.set("vi-VN")
        self.addCleanup(language.reset, token)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(app.database.Base.metadata.create_all)
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.project = Project(id="p", user_id="u", title="Mơ {1}", genre="Tâm lý")
        self.db.add(self.project)
        await self.db.commit()

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()

    async def saved(self):
        await self.db.rollback()  # leave only what the flow committed
        rows = (await self.db.execute(select(Character))).scalars().all()
        return {c.name: (c.age, c.gender) for c in rows}

    def test_blank_values_count_as_missing(self):
        for blank in (None, "", " ", 0, "0", "…", "None", "null"):
            with self.subTest(blank=blank):
                data = person("Mai", age=blank, gender=blank)
                self.assertEqual(incomplete([data]), [data])
                self.assertNotIn("age", data)  # str(data.get("age", "")) is then "" and not "None"
                self.assertNotIn("gender", data)

    def test_usable_values_are_kept_as_text(self):
        data = person("Mai", age=27, gender="nữ", appearance=["Tóc dài.", "Áo xanh."])
        self.assertEqual(incomplete([data]), [])
        self.assertEqual((data["age"], data["gender"], data["appearance"]), ("27", "Nữ", "Tóc dài.\nÁo xanh."))
        data = person("Rồng", age="hơn 1000 tuổi", gender="Không rõ")
        self.assertEqual(incomplete([data]), [])
        self.assertEqual(data["age"], "hơn 1000 tuổi")

    def test_organizations_are_left_alone(self):
        organization = {"name": "Hội", "is_organization": True, "age": None}
        self.assertEqual(incomplete([organization, "x", None]), [])
        self.assertEqual(organization, {"name": "Hội", "is_organization": True, "age": None})

    def test_identity(self):
        self.assertEqual(identity("protagonist", "25", "Nữ"), "protagonist, Tuổi: 25, Giới tính: Nữ")
        self.assertEqual(identity("supporting", "None", None), "supporting")
        self.assertEqual(identity(None, None, None), "")

    async def test_nothing_is_requested_when_complete(self):
        ai = fake_ai()
        await fill_missing_details(ai, self.project, [person("Linh", age=25, gender="Nữ"), {"name": "Hội", "is_organization": True}])
        ai.call_with_json_retry.assert_not_awaited()

    async def test_only_missing_details_are_filled(self):
        ai = fake_ai([
            {"name": "anh tú", "age": 32, "gender": "nam", "background": "Khác."},
            {"name": "Mai", "age": 40, "gender": "Nữ"},
            {"name": "Người lạ", "age": 99},
        ])
        cast = [person("Linh", age=25, gender="Nữ"), person("Mai", age=27), person("Anh Tú")]
        existing = [Character(name="Hoa", role_type="supporting", age="60", gender="Nữ"), person("Bình", age="8", gender="Nam"),
                    Character(name="Hội", is_organization=True)]
        await fill_missing_details(ai, self.project, cast, existing, provider="ollama", model="m")
        self.assertEqual([(c["age"], c["gender"]) for c in cast], [("25", "Nữ"), ("27", "Nữ"), ("32", "Nam")])
        self.assertEqual(cast[2]["background"], PROSE["background"])
        call = ai.call_with_json_retry.await_args.kwargs
        self.assertEqual((call["provider"], call["model"], call["auto_mcp"]), ("ollama", "m", False))
        prompt = call["prompt"]
        self.assertIn("“Mơ {1}”", prompt)
        self.assertEqual(json.loads(prompt[prompt.rindex("\n[\n"):]), [{"name": "Mai", "gender": "…"}, {"name": "Anh Tú", "age": 0, "gender": "…"}])
        for line in ("- Linh: supporting, Tuổi: 25, Giới tính: Nữ", "- Hoa: supporting, Tuổi: 60, Giới tính: Nữ", "- Bình: supporting, Tuổi: 8, Giới tính: Nam"):
            self.assertIn(line, prompt)
        self.assertNotIn("Hội", prompt)
        self.assertNotIn("personality viết", prompt)  # no rules for details that are not missing

    async def test_a_single_answer_may_miss_the_name(self):
        data = person("Mai")
        await fill_missing_details(fake_ai({"age": "27", "gender": "Nữ"}), self.project, [data])
        self.assertEqual((data["age"], data["gender"]), ("27", "Nữ"))

    async def test_a_failed_or_useless_answer_keeps_the_characters(self):
        for ai in (fake_ai(error=ValueError("JSON")), fake_ai([]), fake_ai(["x"]), fake_ai([{"name": "Mai", "age": 0, "gender": "…"}])):
            data = person("Mai", age=None)
            await fill_missing_details(ai, self.project, [data])
            self.assertEqual(data, person("Mai"))

    async def test_request_is_localized(self):
        for locale, han in (("vi-VN", False), ("en-US", False), ("zh-CN", True)):
            token = language.set(locale)
            try:
                ai = fake_ai([])
                await fill_missing_details(ai, Project(title="T"), [{"name": "A"}])
                prompt = ai.call_with_json_retry.await_args.kwargs["prompt"]
                (self.assertRegex if han else self.assertNotRegex)(prompt, r"[一-鿿]")
            finally:
                language.reset(token)

    def test_prompts_ask_for_every_detail(self):
        for locale, genders in (("vi-VN", "Nam, Nữ, Khác"), ("en-US", "Male, Female or Other")):
            for key in ("CHARACTERS_BATCH_GENERATION", "SINGLE_CHARACTER_GENERATION", "AUTO_CHARACTER_GENERATION"):
                with self.subTest(locale=locale, key=key):
                    template = catalog(locale)[key]
                    self.assertIn(genders, template)
                    self.assertIn('"age": 0', template)
                    self.assertNotIn('"age": "…"', template)

    async def test_heartbeats_until_done(self):
        async def work(error=None):
            await asyncio.sleep(0.05)
            if error:
                raise error
        beats = [beat async for beat in heartbeats_until_done(work(), 0.01)]
        self.assertTrue(beats and all(beat is HEARTBEAT for beat in beats))
        with self.assertRaises(ValueError):
            async for _ in heartbeats_until_done(work(ValueError()), 0.01):
                pass

    async def test_wizard_saves_the_added_details(self):
        cast = [person("Linh", role_type="protagonist", age=25, gender="Nữ"), person("Mai"), person("Anh Tú", age=None, gender=None),
                {"name": "Hội", "is_organization": True, "role_type": "supporting"}]
        ai = fake_ai([{"name": "Mai", "age": 27, "gender": "Nữ"}, {"name": "Anh Tú", "age": 32, "gender": "Nam"}], json.dumps(cast))
        with patch.object(wizard_stream.knowledge_service, "get_generation_context", AsyncMock(return_value="")):
            events = [e async for e in wizard_stream.characters_generator({"project_id": "p", "count": 4, "user_id": "u"}, self.db, ai)]
        self.assertTrue(any("正在补全角色缺少的信息" in event for event in events))
        self.assertEqual(await self.saved(), {"Linh": ("25", "Nữ"), "Mai": ("27", "Nữ"), "Anh Tú": ("32", "Nam"), "Hội": (None, None)})

    async def test_wizard_accepts_a_list_without_brackets(self):
        people = [person("Hoa", role_type="protagonist", age=28, gender="Nữ"), person("Bé", age=7, gender="Nữ")]
        ai = fake_ai(stream=",\n".join(json.dumps(item, ensure_ascii=False) for item in people))
        with patch.object(wizard_stream.knowledge_service, "get_generation_context", AsyncMock(return_value="")):
            [event async for event in wizard_stream.characters_generator({"project_id": "p", "count": 2, "user_id": "u"}, self.db, ai)]
        self.assertEqual(await self.saved(), {"Hoa": ("28", "Nữ"), "Bé": ("7", "Nữ")})

    async def test_single_character_saves_the_added_details(self):
        self.db.add(Character(project_id="p", name="Linh", role_type="protagonist", age="25", gender="Nữ"))
        await self.db.commit()
        ai = fake_ai([{"name": "Hoa", "age": 58, "gender": "nữ"}], json.dumps({"name": "Hoa", "age": None, **PROSE}))
        request = SimpleNamespace(state=SimpleNamespace(user_id="u"))
        with patch.object(characters.knowledge_service, "get_generation_context", AsyncMock(return_value="")):
            response = await characters.generate_character_stream(CharacterGenerateRequest(project_id="p"), request, self.db, ai)
            events = [event async for event in response.body_iterator]
        self.assertTrue(any("正在补全角色缺少的信息" in event for event in events))
        self.assertEqual((await self.saved())["Hoa"], ("58", "Nữ"))
        self.assertIn("- Linh: protagonist, Tuổi: 25, Giới tính: Nữ", ai.call_with_json_retry.await_args.kwargs["prompt"])

    async def test_automatic_character_gets_the_details(self):
        ai = fake_ai()
        ai.call_with_json_retry = AsyncMock(side_effect=[{"name": "Hoa", **PROSE}, [{"name": "Hoa", "age": 58, "gender": "Nữ"}]])
        existing = [Character(name="Linh", role_type="protagonist", age="25", gender="Nữ")]
        service = AutoCharacterService(ai)
        with patch("app.services.auto_character_service.knowledge_service.get_generation_context", AsyncMock(return_value="")):
            data = await service._generate_character_details({"name": "Hoa"}, self.project, existing, self.db, "u", False)
        self.assertEqual((data["age"], data["gender"]), ("58", "Nữ"))
        self.assertIn("Tuổi: 25, Giới tính: Nữ", ai.call_with_json_retry.await_args_list[0].kwargs["prompt"])

    async def test_book_import_saves_the_added_details(self):
        ai = fake_ai()
        ai.call_with_json_retry = AsyncMock(side_effect=[
            [person("Linh", age=25, gender="Nữ"), person("Mai", age=None)], [{"name": "Mai", "age": 27, "gender": "Nữ"}],
        ])
        created = await BookImportService()._generate_characters_and_organizations_from_project(
            db=self.db, user_id="u", project=self.project, count=5, ai_service=ai,
        )
        await self.db.commit()
        self.assertEqual(created, 2)
        self.assertEqual(await self.saved(), {"Linh": ("25", "Nữ"), "Mai": ("27", "Nữ")})


if __name__ == "__main__":
    unittest.main()
