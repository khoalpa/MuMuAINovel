import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database  # Initialize model metadata in application startup order.
from app.api import wizard_stream
from app.api.characters import update_character
from app.models.career import Career, CharacterCareer
from app.models.character import Character
from app.models.project import Project
from app.schemas.character import CharacterUpdate
from app.services.ai_service import AIService
from app.services.career_data import assigned_careers
from app.services.prompt_language import language

RECORDER = SimpleNamespace(id="rec", name="Ghi Chép", type="main", max_stage=10)
DESIGNER = SimpleNamespace(id="des", name="Thiết Kế", type="sub", max_stage=5)
HEALER = SimpleNamespace(id="hea", name="Chữa Lành", type="sub", max_stage=5)
COOK = SimpleNamespace(id="coo", name="Nấu Ăn", type="sub", max_stage=5)
CAREERS = [RECORDER, DESIGNER, HEALER, COOK]


def assignment(main=None, stage=1, *subs):
    return {"main_career": main, "main_stage": stage, "sub_careers": [{"career": name, "stage": level} for name, level in subs]}


class CharacterCareerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        token = language.set("vi-VN")
        self.addCleanup(language.reset, token)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(app.database.Base.metadata.create_all)
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.db.add(Project(id="p", user_id="u", title="Mơ", genre="Tâm lý"))
        self.db.add_all([Career(project_id="p", stages="[]", **vars(career)) for career in CAREERS])
        await self.db.commit()

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()

    async def links(self):
        """What the flow committed: each character's fields, which the form shows, and the linked careers."""
        await self.db.rollback()
        result = {}
        for character in (await self.db.execute(select(Character))).scalars().all():
            rows = (await self.db.execute(select(CharacterCareer).where(CharacterCareer.character_id == character.id))).scalars().all()
            fields = [("main", character.main_career_id, character.main_career_stage)] if character.main_career_id else []
            fields += [("sub", sub["career_id"], sub["stage"]) for sub in json.loads(character.sub_careers or "[]")]
            self.assertCountEqual(fields, [(row.career_type, row.career_id, row.current_stage) for row in rows])
            result[character.name] = fields
        return result

    async def add_swapped_character(self):
        """The state the wizard used to leave behind."""
        self.db.add(Character(id="mai", project_id="p", name="Mai", main_career_id="des", main_career_stage=3,
                              sub_careers='[{"career_id": "rec", "stage": 1}]'))
        await self.db.flush()
        self.db.add_all([CharacterCareer(character_id="mai", career_id="des", career_type="main", current_stage=3),
                         CharacterCareer(character_id="mai", career_id="rec", career_type="sub", current_stage=1)])
        await self.db.commit()

    async def save(self, main, stage, subs, **fields):
        update = CharacterUpdate(main_career_id=main, main_career_stage=stage, sub_careers=json.dumps(subs), **fields)
        return await update_character("mai", update, SimpleNamespace(state=SimpleNamespace(user_id="u")), self.db)

    def test_matching_types_are_kept(self):
        self.assertEqual(assigned_careers(assignment("Ghi Chép", 3, ("Thiết Kế", 2)), CAREERS), ((RECORDER, 3), [(DESIGNER, 2)]))

    def test_swapped_careers_are_put_back_with_their_stages(self):
        self.assertEqual(assigned_careers(assignment("Thiết Kế", 3, ("Ghi Chép", 1)), CAREERS), ((RECORDER, 1), [(DESIGNER, 3)]))

    def test_a_sub_career_never_becomes_the_main_one(self):
        self.assertEqual(assigned_careers(assignment("Thiết Kế", 3), CAREERS), (None, [(DESIGNER, 3)]))

    def test_a_shared_name_uses_the_field_it_was_written_in(self):
        twin = SimpleNamespace(id="twin", name="Ghi Chép", type="sub", max_stage=5)
        self.assertEqual(assigned_careers(assignment("Ghi Chép", 1, ("Ghi Chép", 2)), [twin, RECORDER]), ((RECORDER, 1), [(twin, 2)]))

    def test_repeated_unknown_and_extra_careers_are_left_out(self):
        reply = assignment("Ghi Chép", 1, ("Ghi Chép", 4), ("Bay", 1), ("Thiết Kế", 1), ("Thiết Kế", 2), ("Chữa Lành", 1), ("Nấu Ăn", 1))
        self.assertEqual(assigned_careers(reply, CAREERS), ((RECORDER, 1), [(DESIGNER, 1), (HEALER, 1)]))

    def test_unusual_replies(self):
        for reply in (None, [], "x", {}, {"main_career": None, "sub_careers": None}):
            self.assertEqual(assigned_careers(reply, CAREERS), (None, []))
        reply = {"main_career": " Ghi Chép ", "main_stage": "Cấp 99", "sub_careers": ["Thiết Kế", {"career": "Chữa Lành", "stage": 0}]}
        self.assertEqual(assigned_careers(reply, CAREERS), ((RECORDER, 10), [(DESIGNER, 1), (HEALER, 1)]))

    async def test_wizard_saves_every_career_under_its_own_type(self):
        def person(name, career_assignment):
            return {"name": name, "is_organization": False, "role_type": "supporting", "age": 27, "gender": "Nữ", "personality": "Trầm lặng.",
                    "background": "Sống một mình.", "appearance": "Tóc dài.", "career_assignment": career_assignment}

        cast = [person("Linh", assignment("Ghi Chép", 3, ("Thiết Kế", 2))), person("Mai", assignment("Thiết Kế", 3, ("Ghi Chép", 1))),
                person("Tú", assignment("Ghi Chép", 5, ("Ghi Chép", 1)))]

        async def generate_text_stream(**_):
            yield json.dumps(cast)
        ai = SimpleNamespace(generate_text_stream=generate_text_stream, _clean_json_response=AIService._clean_json_response,
                             default_model="m", call_with_json_retry=AsyncMock(return_value=[]))
        with patch.object(wizard_stream.knowledge_service, "get_generation_context", AsyncMock(return_value="")):
            async for _ in wizard_stream.characters_generator({"project_id": "p", "count": 3, "user_id": "u"}, self.db, ai):
                pass
        self.assertEqual(await self.links(), {"Linh": [("main", "rec", 3), ("sub", "des", 2)], "Mai": [("main", "rec", 1), ("sub", "des", 3)],
                                              "Tú": [("main", "rec", 5)]})

    async def test_a_sub_career_can_become_the_main_one(self):
        await self.add_swapped_character()
        response = await self.save("rec", 1, [{"career_id": "des", "stage": 3}], appearance="Tóc ngắn.")
        self.assertEqual((response["main_career_id"], response["sub_careers"]), ("rec", [{"career_id": "des", "stage": 3}]))
        self.assertEqual(await self.links(), {"Mai": [("main", "rec", 1), ("sub", "des", 3)]})

    async def test_subs_that_cannot_be_linked_are_not_kept_as_bare_ids(self):
        await self.add_swapped_character()
        await self.save("rec", 1, [{"career_id": "rec", "stage": 1}, {"career_id": "gone", "stage": 1}, {"career_id": None},
                                   {"career_id": "hea", "stage": 2}, {"career_id": "hea", "stage": 4}])
        self.assertEqual(await self.links(), {"Mai": [("main", "rec", 1), ("sub", "hea", 2)]})

    async def test_subs_can_be_removed_and_saved_again(self):
        await self.add_swapped_character()
        for subs in ([{"career_id": "des", "stage": 2}], [{"career_id": "des", "stage": 4}], []):
            await self.save("rec", 2, subs)
            self.assertEqual(await self.links(), {"Mai": [("main", "rec", 2)] + [("sub", sub["career_id"], sub["stage"]) for sub in subs]})

    async def test_a_rejected_main_career_changes_nothing(self):
        await self.add_swapped_character()
        with self.assertRaises(HTTPException) as caught:
            await self.save("des", 3, [])
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(await self.links(), {"Mai": [("main", "des", 3), ("sub", "rec", 1)]})


if __name__ == "__main__":
    unittest.main()
