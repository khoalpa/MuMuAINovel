"""The origin of characters: who follows the story, and how it reaches descriptions, pictures and export files."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

import app.database  # Initialize model metadata in application startup order.
from app.api import character_appearance, characters, wizard_stream
from app.api.settings import get_user_ai_service
from app.models.character import Character
from app.models.project import Project
from app.models.relationship import CharacterRelationship
from app.schemas.character import CharacterGenerateRequest
from app.services.appearance_service import is_blood
from app.services.auto_character_service import AutoCharacterService
from app.services.book_import_service import BookImportService
from app.services.character_data import correct_colors, identity, settle_origins
from app.services.import_export_service import ImportExportService
from app.services.prompt_language import catalog, language
from app.services.prompt_service import PromptService
from tests.test_character_data import fake_ai, person
from tests.test_portraits import AppCase

VN = "người Việt Nam"


class SettleTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(language.reset, language.set("vi-VN"))

    def settle(self, *origins, story=None):
        project = SimpleNamespace(people_origin=story)
        people = [{"name": str(n), "origin": origin} for n, origin in enumerate(origins)]
        settle_origins(project, people)
        return project.people_origin, [item.get("origin") for item in people]

    def test_the_first_characters_decide_for_the_story(self):
        self.assertEqual(self.settle("Người Việt Nam", "người  Pháp", VN), ("Người Việt Nam", [None, "người Pháp", None]))
        self.assertEqual(self.settle(VN), (None, [VN]), "one character says too little")
        self.assertEqual(self.settle(VN, "người Pháp"), (None, [VN, "người Pháp"]))

    def test_the_story_is_never_changed_once_it_has_one(self):
        self.assertEqual(self.settle("người Nhật", "người Nhật", "NGƯỜI VIỆT NAM", story=VN), (VN, ["người Nhật", "người Nhật", None]))

    def test_two_spellings_are_one_origin(self):
        self.assertEqual(self.settle("Việt Nam", VN), ("Việt Nam", [None, None]))
        self.assertEqual(self.settle("Việt Nam", "Việt Nam gốc Pháp", story=VN), (VN, [None, "Việt Nam gốc Pháp"]))

    def test_useless_values(self):
        self.assertEqual(self.settle("…", None, "Chưa xác định", ["x" * 200]), (None, [None, None, None, "x" * 100]))
        project = SimpleNamespace(people_origin=None)
        hall = {"name": "Hội", "is_organization": True, "origin": VN}
        for broken in (None, {}, [None, "x", hall, dict(hall)]):
            settle_origins(project, broken)
        self.assertEqual((project.people_origin, "origin" in hall), (None, False))

    def test_identity(self):
        self.assertEqual(identity("supporting", "40", "Nam", "người Pháp"), "supporting, Tuổi: 40, Giới tính: Nam, Nguồn gốc: người Pháp")

    def colors(self, looks, origin=None, story=VN, asked=""):
        people = [{"name": "Mai", "origin": origin, "appearance": looks}]
        correct_colors(SimpleNamespace(people_origin=story), people, asked)
        return people[0]["appearance"]

    def test_colors_that_do_not_fit_the_origin(self):
        for looks, expected in (
            ("Mai có thân hình nhỏ nhắn, mái tóc vàng óng mượt, đôi mắt xanh sáng. Áo vàng, váy xanh.",
             "Mai có thân hình nhỏ nhắn, mái tóc đen óng mượt, đôi mắt nâu sáng. Áo vàng, váy xanh."),
            ("Tóc vàng hoe. Tóc dài màu vàng nhạt, xõa vai.", "Tóc đen. Tóc dài màu đen, xõa vai."),
            ("mái tóc vàng óng vì nắng", "mái tóc đen óng"),
            ("mái tóc ngắn bạch kim và đôi mắt to tròn màu xanh dương", "mái tóc ngắn đen và đôi mắt to tròn màu nâu"),
            ("đôi mắt trong xanh, tóc đỏ rực", "đôi mắt nâu, tóc đen"),
        ):
            self.assertEqual(self.colors(looks), expected)
            self.assertEqual(self.colors(looks, origin="người Nhật", story=None), expected)
            for kept in ({"origin": "người Pháp"}, {"origin": "con lai Việt Pháp"}, {"story": None}, {"asked": "Mai có mái tóc vàng"}, {"asked": "tóc nhuộm"}):
                self.assertEqual(self.colors(looks, **kept), looks, kept)

    def test_colors_that_stay(self):
        for looks in ("mái tóc đỏ nhuộm sáng", "Tóc nhuộm vàng hoe.", "mái tóc vàng hoe do nhuộm màu", "đôi mắt xanh nhờ kính áp tròng", "tóc buộc nơ đỏ", "tóc bạc",
                      "mái tóc nâu sẫm", "quầng mắt xanh xao", "mắt kính xanh", "long black hair", "黑发"):
            self.assertEqual(self.colors(looks), looks)
        self.assertEqual(self.colors("Tóc đỏ nhuộm. Mắt xanh."), "Tóc đỏ nhuộm. Mắt nâu.")
        for broken in (None, {}, [None, "x", {"name": "Hội", "is_organization": True, "appearance": "tóc vàng"}, {"name": "A"}, {"name": "B", "appearance": None}]):
            correct_colors(SimpleNamespace(people_origin=VN), broken)

    def test_relations_by_blood(self):
        for name in ("mẹ", "Con gái", "con gái của Linh", "bà nội", "em trai", "anh ruột", "cháu ngoại", "chú ruột", "Mother", "younger brother",
                     "granddaughter", "twin sister", "母亲", "女儿", "姐妹", "子女"):
            self.assertTrue(is_blood(name), name)
        for name in (None, "", "mẹ kế", "mẹ chồng", "con nuôi", "con rể", "chị dâu", "anh rể", "bố dượng", "con nợ", "cô giáo", "ông chủ", "bạn gái",
                     "bà hàng xóm", "em họ hàng xóm nuôi", "chồng", "stepmother", "mother-in-law", "adopted son", "foster child", "godfather", "friend",
                     "养父", "岳母", "师父", "配偶", "朋友"):
            self.assertFalse(is_blood(name), name)

    def test_prompts_ask_for_it_before_the_looks(self):
        for locale in ("vi-VN", "en-US"):
            for key in ("CHARACTERS_BATCH_GENERATION", "SINGLE_CHARACTER_GENERATION", "AUTO_CHARACTER_GENERATION"):
                with self.subTest(locale=locale, key=key):
                    example = catalog(locale)[key].split("\n  \"name\"" if "BATCH" not in key else "\n    \"name\"", 1)[1]
                    self.assertLess(example.index('"origin"'), example.index('"appearance"'))


class FlowTests(AppCase):
    """Every way to get characters from the AI keeps what differs from the story."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.addCleanup(language.reset, language.set("vi-VN"))
        self.cast = [person("Hoa", role_type="protagonist", age=28, gender="Nữ", origin=VN), person("Bé", age=7, gender="Nữ", origin=VN, appearance="Mái tóc vàng óng, mắt xanh."),
                     person("Paul", age=40, gender="Nam", origin="người Pháp", appearance="Mái tóc vàng óng, mắt xanh.")]
        for module in (characters, wizard_stream):
            patcher = patch.object(module.knowledge_service, "get_generation_context", AsyncMock(return_value=""))
            patcher.start()
            self.addCleanup(patcher.stop)

    async def origins(self, project="p2"):
        async with self.sessions() as db:
            rows = (await db.execute(select(Character).where(Character.project_id == project))).scalars().all()
            return (await db.get(Project, project)).people_origin, {row.name: (row.origin, row.origin_or_default) for row in rows}

    async def looks(self, name):
        async with self.sessions() as db:
            return await db.scalar(select(Character.appearance).where(Character.project_id == "p2", Character.name == name).order_by(Character.created_at.desc()).limit(1))

    async def test_the_wizard(self):
        async with self.sessions() as db:
            async for _ in wizard_stream.characters_generator({"project_id": "p2", "count": 3, "user_id": "u1"}, db, fake_ai(stream=json.dumps(self.cast))):
                pass
        self.assertEqual(await self.origins(), (VN, {"Hoa": (None, VN), "Bé": (None, VN), "Paul": ("người Pháp", "người Pháp")}))
        self.assertEqual((await self.looks("Bé"), await self.looks("Paul")), ("Mái tóc đen óng, mắt nâu.", "Mái tóc vàng óng, mắt xanh."))

    async def test_an_imported_book(self):
        ai = fake_ai()
        ai.call_with_json_retry = AsyncMock(return_value=self.cast)
        async with self.sessions() as db:
            await BookImportService()._generate_characters_and_organizations_from_project(
                db=db, user_id="u1", project=await db.get(Project, "p2"), count=5, ai_service=ai)
            await db.commit()
        self.assertEqual((await self.origins())[0], VN)
        self.assertEqual(await self.looks("Bé"), "Mái tóc vàng óng, mắt xanh.", "the book may say so")
        self.assertIn("\nNguồn gốc nhân vật: Chưa xác định\n", ai.call_with_json_retry.await_args.kwargs["prompt"])

    async def test_a_single_character(self):
        async with self.sessions() as db:
            (await db.get(Project, "p2")).people_origin = VN
            db.add(Character(project_id="p2", name="Paul", role_type="supporting", origin="người Pháp"))
            await db.commit()
        for reply, kept in ((self.cast[0], None), ({**self.cast[1], "origin": "người Nhật"}, "người Nhật")):
            prompts = []

            async def stream(**options):
                prompts.append(options["prompt"])
                yield json.dumps(reply)
            ai = fake_ai()
            ai.generate_text_stream = stream
            async with self.sessions() as db:
                response = await characters.generate_character_stream(
                    CharacterGenerateRequest(project_id="p2"), SimpleNamespace(state=SimpleNamespace(user_id="u1")), db, ai)
                [event async for event in response.body_iterator]
            self.assertIn("- Nguồn gốc nhân vật: người Việt Nam\n", prompts[0])
            self.assertRegex(prompts[0], r"- Paul .*Nguồn gốc: người Pháp")
            self.assertEqual((await self.origins())[1][reply["name"]][0], kept)
        self.assertEqual(await self.looks("Bé"), "Mái tóc đen óng, mắt nâu.")

    async def test_a_character_the_plot_needs(self):
        ai = fake_ai()
        ai.call_with_json_retry = AsyncMock(side_effect=lambda **_: dict(self.cast[2]))
        service = AutoCharacterService(ai)
        async with self.sessions() as db:
            project = await db.get(Project, "p2")
            with patch("app.services.auto_character_service.knowledge_service.get_generation_context", AsyncMock(return_value="")):
                data = await service._generate_character_details({"name": "Paul"}, project, [], db, "u1", False)
                self.cast[2]["origin"] = VN
                child = await service._generate_character_details({"name": "Paul"}, project, [], db, "u1", False)
                self.assertEqual((data["appearance"], child["appearance"]), ("Mái tóc vàng óng, mắt xanh.", "Mái tóc đen óng, mắt nâu."))
            await service._create_character_record("p2", data, db)
            await db.commit()
        self.assertEqual(await self.origins(), (None, {"Paul": ("người Pháp", "người Pháp")}))


class AppTests(AppCase):
    async def put(self, path, **body):
        response = await self.client.put(f"/api/{path}", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_pictures_follow_the_character_then_the_story(self):
        async def first_line(key):
            return (await self.client.get(f"/api/characters/{key}/portrait/prompt")).json()["prompt"].split("\n\n")[1].split("\n")[0]

        self.assertEqual(await first_line("linh"), "Nữ, 25 tuổi")
        self.assertEqual((await self.put("projects/p1", people_origin=VN))["people_origin"], VN)
        self.assertEqual(await first_line("linh"), "Nữ, 25 tuổi, người Việt Nam")
        self.assertEqual((await self.put("characters/linh", origin="người Pháp"))["origin"], "người Pháp")
        self.assertEqual(await first_line("linh"), "Nữ, 25 tuổi, người Pháp")
        await self.put("characters/linh", origin="  ")
        self.assertEqual(await first_line("linh"), "Nữ, 25 tuổi, người Việt Nam")
        self.assertEqual(await first_line("hoi"), "Nhà gỗ", "a place has none")
        self.assertEqual((await self.client.put("/api/characters/linh", json={"origin": "x" * 101})).status_code, 422)

        async with self.sessions() as db:
            mai = await db.get(Character, "mai")
        self.assertIn("Mai: người Việt Nam, Cầm bút", await PromptService.build_scene_prompt("Bến sông", [], [mai], "Tranh"))

    async def test_a_created_character(self):
        response = await self.client.post("/api/characters", json={"project_id": "p1", "name": "Paul", "origin": "người Pháp"})
        self.assertEqual((response.status_code, response.json().get("origin")), (200, "người Pháp"), response.text)
        listed = (await self.client.get("/api/characters/project/p1")).json()["items"]
        self.assertEqual({item["name"]: item["origin"] for item in listed if item["origin"]}, {"Paul": "người Pháp"})

    async def test_export_files(self):
        await self.put("projects/p1", people_origin=VN)
        await self.put("characters/linh", origin="người Pháp")
        data = (await self.client.post("/api/projects/p1/export-data", json={})).json()
        response = await self.client.post(
            "/api/projects/import", files={"file": ("a.json", json.dumps(data).encode(), "application/json")})
        copy = response.json()["project_id"]
        async with self.sessions() as db:
            rows = (await db.execute(select(Character).where(Character.project_id == copy))).scalars().all()
            self.assertEqual({row.name: row.origin_or_default for row in rows if not row.is_organization},
                             {"Linh": "người Pháp", "Tú": VN, "Mai": VN})
            cards = await ImportExportService.export_characters(["linh"], db)
            await ImportExportService.import_characters(cards, "p2", "u1", db)
            await db.commit()
            self.assertEqual(await db.scalar(select(Character.origin).where(Character.project_id == "p2")), "người Pháp")

    async def test_relatives_in_a_description(self):
        ai = SimpleNamespace(call_with_json_retry=AsyncMock(return_value={"hair": "Tóc đen."}))
        application = self.client._transport.app
        application.include_router(character_appearance.router, prefix="/api")
        application.dependency_overrides[get_user_ai_service] = lambda: ai
        async with self.sessions() as db:
            (await db.get(Project, "p1")).people_origin = VN
            db.add_all([
                CharacterRelationship(project_id="p1", character_from_id="linh", character_to_id="mai", relationship_name="con gái"),
                CharacterRelationship(project_id="p1", character_from_id="mai", character_to_id="tu", relationship_name="mẹ kế"),
            ])
            await db.commit()

        async def prompt(**body):
            response = await self.client.post("/api/characters/appearance", json={"project_id": "p1", **body})
            self.assertEqual(response.status_code, 200, response.text)
            return ai.call_with_json_retry.await_args.kwargs["prompt"]

        text = await prompt(character_id="mai", name="Mai", age="7")
        self.assertIn("Tên: Mai\nTuổi: 7\nNguồn gốc: người Việt Nam\n", text)
        family, others = text.index("- Linh: Tóc dài\n"), text.index("- Tú: Tóc ngắn\n")
        self.assertLess(family, others)
        self.assertEqual(text.count("- Linh: "), 1, "a relative is not among those to differ from")
        self.assertIn("Nguồn gốc: người Pháp\n", await prompt(character_id="mai", name="Mai", origin="người Pháp"))
        text = await prompt(name="Mới")
        self.assertIn("nhuộm của họ:\nChưa xác định\nChiều cao", text)


if __name__ == "__main__":
    unittest.main()
