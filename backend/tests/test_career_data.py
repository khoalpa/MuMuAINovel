import json
import unittest
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database  # Initialize model metadata in application startup order.
from app.api.careers import get_careers
from app.models.career import Career
from app.models.project import Project
from app.services.career_data import career_bonuses, career_stages, clean_career_system
from app.services.career_service import CareerService
from app.services.chapter_context_service import _stage_name
from app.services.prompt_language import language

# The shape qwen3 produced: one field name kept a space and a quote.
BROKEN = [
    {"level": 1, "name": "Ghi Chép", "description": "Ghi lại giấc mơ."},
    {"level": 2, ' "name': "Tái Sinh", "description": "Gợi lại ký ức."},
]


class CareerDataTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        token = language.set("vi-VN")
        self.addCleanup(language.reset, token)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(app.database.Base.metadata.create_all)
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.db.add(Project(id="p", user_id="u", title="Mơ"))
        await self.db.commit()

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()

    async def list_careers(self):
        return await get_careers("p", SimpleNamespace(state=SimpleNamespace(user_id="u")), self.db)

    def test_valid_stages_are_unchanged(self):
        stages = [{"level": 0, "name": "A", "description": "a", "extra": 1}, {"level": 3, "name": "B", "description": ""}]
        self.assertEqual(career_stages(stages), stages)
        self.assertEqual(career_stages(json.dumps(stages)), stages)

    def test_broken_field_name_is_repaired(self):
        self.assertEqual(career_stages(BROKEN)[1], {"level": 2, "name": "Tái Sinh", "description": "Gợi lại ký ức."})
        self.assertIn(' "name', BROKEN[1])  # the caller's data is not modified

    def test_a_usable_value_is_not_replaced_by_its_broken_twin(self):
        for stage in ({"name": "Đúng", '"name': "Sai"}, {'"name': "", "name": "Đúng"}):
            self.assertEqual(career_stages([stage])[0]["name"], "Đúng")

    def test_wrong_types_and_missing_fields(self):
        stages = career_stages([{"level": "1", "name": "A"}, "B", {"level": "Cấp 3", "name": None, "description": ["x", "y"]}, None, {}])
        self.assertEqual([(s["level"], s["name"], s["description"]) for s in stages],
                         [(1, "A", ""), (2, "B", ""), (3, "cấp 3", "x\ny"), (5, "cấp 5", "")])

    def test_unreadable_values_become_empty(self):
        for value in (None, "", "{broken", "null", "{}", 5):
            self.assertEqual(career_stages(value), [])
        for value in (None, "", "{broken", "[]", {}):
            self.assertIsNone(career_bonuses(value))

    def test_bonuses_are_text(self):
        self.assertEqual(career_bonuses('{" \\"strength": 10, "wit": "+5%"}'), {"strength": "10", "wit": "+5%"})

    def test_stage_name_in_prompts(self):
        career = Career(stages=json.dumps(BROKEN))
        self.assertEqual(_stage_name(career, 2), "Tái Sinh")
        self.assertEqual(_stage_name(career, 9), "cấp 9")

    def test_unusable_name_and_max_stage_are_left_to_the_caller(self):
        career = clean_career_system({"main_careers": [{"name": "", "max_stage": "nhiều"}, "x"]})["main_careers"]
        self.assertEqual(career, [{"stages": [], "attribute_bonuses": None}])

    async def test_list_loads_with_a_broken_stored_stage_and_does_not_rewrite_it(self):
        stored = json.dumps(BROKEN, ensure_ascii=False)
        self.db.add_all([
            Career(project_id="p", name="Chính", type="main", stages=stored, attribute_bonuses='{"strength": 10}'),
            Career(project_id="p", name="Phụ", type="sub", stages="[]"),
        ])
        await self.db.commit()
        careers = await self.list_careers()
        self.assertEqual([c.name for c in careers.main_careers + careers.sub_careers], ["Chính", "Phụ"])
        self.assertEqual(careers.main_careers[0].stages[1].name, "Tái Sinh")
        await self.db.commit()
        self.assertEqual((await self.db.execute(select(Career.stages).where(Career.name == "Chính"))).scalar_one(), stored)

    async def test_broken_reply_is_saved_clean(self):
        created = await CareerService.parse_and_save_careers({
            '"main_careers': [{' "name': "Chính", "stages": BROKEN, "max_stage": "10 cấp", "attribute_bonuses": {"strength": 10}}],
            "sub_careers": [{"name": "Phụ", "stages": None}],
        }, "p", self.db)
        self.assertEqual(created, {"main_careers": ["Chính"], "sub_careers": ["Phụ"]})
        career = (await self.db.execute(select(Career).where(Career.type == "main"))).scalar_one()
        self.assertEqual([stage["name"] for stage in json.loads(career.stages)], ["Ghi Chép", "Tái Sinh"])
        self.assertEqual((career.max_stage, json.loads(career.attribute_bonuses)), (10, {"strength": "10"}))
        self.assertEqual((await self.list_careers()).total, 2)


if __name__ == "__main__":
    unittest.main()
