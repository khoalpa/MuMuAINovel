"""Vietnamese forms of address: the words of a relation, the people of a chapter and the check of its dialogue."""
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.api import address_terms as api
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.outline import Outline
from app.models.project import Project
from app.models.relationship import CharacterRelationship
from app.services import address_check
from app.services.address_check import Line, check, judge, personal_words, speech
from app.services.address_terms import (
    Cast, Person, Story, Terms, export_terms, import_terms, is_vietnamese, mentioned, pair_terms, prompt_rules, relatives_in,
)
from app.services.chapter_context_service import OneToManyContextBuilder, OneToOneContextBuilder
from app.services.prompt_language import language

HA = Person("Thu Hạ", "ha", 24, False)
THANH = Person("Bà Thanh", "thanh", 78, False)
HA_SISTER = Person("Thu Hà", "sister", 31, False)
MINH = Person("Quốc Minh", "minh", 45, True)
LINH = Person("Linh", "linh", 25, False)
MAI = Person("Mai", "mai", 25, False)


def words(name, a, b, **kwargs):
    """ "a's own word/word for b | b's own word/word for a" """
    found = pair_terms(name, a, b, **kwargs)
    return found and " | ".join(f"{terms.own[0]}/{terms.call[0]}" for terms in found[1])


class RelationTests(unittest.TestCase):
    def test_family(self):
        for name, a, b, expected in (
            ("bà nội", HA, THANH, "cháu/bà | bà/cháu"),
            ("chị gái", HA, HA_SISTER, "em/chị | chị/em"),
            ("Em gái (xa cách hơn)", HA_SISTER, HA, "chị/em | em/chị"),
            ("mẹ ruột", HA, Person("Hoa", age=50, male=False), "con/mẹ | mẹ/con"),
            ("母亲", HA, Person("Hoa", age=50, male=False), "con/mẹ | mẹ/con"),
            ("con gái", Person("Hoa", age=50, male=False), HA, "mẹ/con | con/mẹ"),
            ("cháu nội", THANH, HA, "bà/cháu | cháu/bà"),
            ("chồng", HA, Person("Nam", age=30, male=True), "em/anh | anh/em"),
            ("vợ chồng", Person("Nam", age=30, male=True), HA, "anh/em | em/anh"),
            ("bà cháu", THANH, HA, "bà/cháu | cháu/bà"),
            ("chị em gái", HA, HA_SISTER, "em/chị | chị/em"),
            ("người cha", HA, Person("Ba", age=55, male=True), "con/cha | cha/con"),
        ):
            with self.subTest(name=name, a=a.name):
                self.assertEqual(words(name, a, b), expected)
                self.assertTrue(pair_terms(name, a, b)[1][0].sure)

    def test_a_relation_stored_the_other_way_round(self):
        self.assertEqual(words("mẹ", Person("Hoa", age=50, male=False), HA), "mẹ/con | con/mẹ")
        self.assertEqual(words("con gái", HA, Person("Hoa", age=50, male=False)), "con/mẹ | mẹ/con")
        self.assertEqual(words("em dâu", Person("Hoa", age=30, male=False), Person("Lan", age=33, male=False)), "chị/em | em/chị")
        # Neither direction fits the gender.
        self.assertIsNone(pair_terms("con trai", HA, Person("Hoa", age=50, male=False)))

    def test_others_follow_age_and_are_not_sure(self):
        for name, a, b, expected in (
            ("Hướng dẫn viên", LINH, Person("Anh Tú", age=32, male=True), "em/anh | anh/em"),
            ("cấp trên", HA, MINH, "em/anh | tôi/em"),
            ("nhân viên", MINH, HA, "tôi/em | em/anh"),
            ("thầy giáo", HA, MINH, "em/thầy | thầy/em"),
            ("hàng xóm", HA, MINH, "cháu/chú | chú/cháu"),
        ):
            with self.subTest(name=name):
                self.assertEqual(words(name, a, b), expected)
                self.assertFalse(pair_terms(name, a, b)[1][0].sure)

    def test_friends(self):
        self.assertEqual(words("bạn thân (tăng sự phụ thuộc)", MAI, LINH), "mình/cậu | mình/cậu")
        self.assertTrue(pair_terms("bạn thân", MAI, LINH)[1][0].sure)
        self.assertFalse(pair_terms("bạn thân", MAI, Person("Nam", age=25, male=True))[1][0].sure)
        self.assertFalse(pair_terms("bạn thân", MAI, Person("Linh", male=False))[1][0].sure)

    def test_nothing_is_guessed_without_grounds(self):
        unknown = Person("X")
        for name, a, b, historical in (
            ("kẻ thù", HA, MINH, False), ("đối thủ cạnh tranh", HA, MINH, False), ("", HA, MINH, False), (None, HA, MINH, False),
            ("sư phụ", HA, MINH, False), ("đồng nghiệp", HA, unknown, False), ("em gái", unknown, HA, False),
            ("con nợ", MINH, HA, True), ("bạn thân", MAI, LINH, True), ("vợ chồng", unknown, HA, False),
        ):
            with self.subTest(name=name):
                self.assertIsNone(pair_terms(name, a, b, historical))
        self.assertEqual(words("mẹ", HA, Person("Hoa", age=50, male=False), historical=True), "con/mẹ | mẹ/con")


class PeopleTests(unittest.TestCase):
    def relatives(self, text, *people):
        return [(found.kin, found.owner.name) for found in relatives_in(text, people or (LINH, HA, HA_SISTER))]

    def test_relatives_without_a_name(self):
        self.assertEqual(self.relatives("Mẹ Linh phát hiện ra cô thường xuyên mơ về người chồng đã mất."), [("mẹ", "Linh")])
        self.assertEqual(self.relatives("Bố Thu Hạ về đến sân. Bà nội của Thu Hạ nhìn theo."), [("bố", "Thu Hạ"), ("bà nội", "Thu Hạ")])
        self.assertEqual(self.relatives("Mẹ Linh gọi. Mẹ của Linh im lặng."), [("mẹ", "Linh")])

    def test_what_is_no_relative(self):
        for text in (
            "Mẹ của Linh đã mất từ năm cô mười tuổi.", "Mẹ Linh qua đời.", "Người mẹ đơn thân tên Linh.",
            "Chồng Linh về muộn.", "Cô đặt tay lên má Linh.", "Mẹ Linhh", "Bà Thanh nhìn Linh.",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.relatives(text, LINH), [])
        self.assertEqual(self.relatives("Mẹ Linh mất bình tĩnh.", LINH), [("mẹ", "Linh")])

    def test_names_in_a_text(self):
        names = ["Lê Thu Hạ", "Mai", "Anh Tú", "Trần Hà"]
        self.assertEqual(mentioned(names, "Thu Hạ gặp Mai ở Hà Nội."), ["Lê Thu Hạ", "Mai"])
        self.assertEqual(mentioned(names, "Maika và Tú"), [])

    def story(self, *relations, overrides=(), genre="Gia đình", characters=(LINH, MAI, HA)):
        gender = {True: "Nam", False: "女", None: None}
        return Story(
            SimpleNamespace(genre=genre, world_time_period="Hiện đại"),
            [SimpleNamespace(id=p.id, name=p.name, age=p.age and f"{p.age} tuổi", gender=gender[p.male], is_organization=False) for p in characters],
            [SimpleNamespace(character_from_id=a, relationship_name=name, character_to_id=b) for a, name, b in relations],
            [SimpleNamespace(speaker_id=a, listener_id=b, from_chapter=chapter, own_terms=own, call_terms=call) for a, b, chapter, own, call in overrides],
        )

    def test_cast_of_a_chapter(self):
        cast = self.story(("mai", "Bạn thân", "linh")).cast("Mẹ Linh gọi điện. Linh tìm đến Mai.")
        self.assertEqual([person.name for person in cast.people], ["Linh", "Mai", "Mẹ của Linh"])
        self.assertEqual(set(cast.table), {("Linh", "Mai"), ("Mai", "Linh"), ("Linh", "Mẹ của Linh"), ("Mẹ của Linh", "Linh")})
        rules = prompt_rules(cast)
        self.assertIn("chưa có hồ sơ: mẹ của Linh.", rules)
        self.assertIn("- Linh nói với Mẹ của Linh: xưng “con”, gọi “mẹ”. Mẹ của Linh nói với Linh: xưng “mẹ”, gọi “con”.", rules)
        self.assertEqual(prompt_rules(self.story().cast("Linh gặp Mai.")), "")

    def test_a_relative_with_a_profile_is_that_character(self):
        mother = Person("Lan", "lan", 50, False)
        cast = self.story(("linh", "mẹ", "lan"), characters=(LINH, mother)).cast("Mẹ Linh gọi cho Linh.")
        self.assertEqual(([person.name for person in cast.people], cast.relatives), (["Linh", "Lan"], []))
        child = Person("Bin", "bin", 5, True)
        cast = self.story(("bin", "mẹ", "linh"), characters=(LINH, child)).cast("Mẹ Linh đón Bin.")
        self.assertEqual(cast.relatives, [])

    def test_the_words_of_the_user_replace_the_derived_ones_from_their_chapter_on(self):
        story = self.story(("mai", "Bạn thân", "linh"), overrides=[("mai", "linh", 3, "tao", "mày, Bà"), ("mai", "linh", 5, "em", "chị")])
        self.assertEqual([story.terms(number)["mai", "linh"].own[0] for number in (1, 3, 4, 5, 9)], ["mình", "tao", "tao", "em", "em"])
        self.assertEqual(story.terms(3)["mai", "linh"].call, ("mày", "bà"))
        self.assertEqual(story.terms(9)["linh", "mai"].own[0], "mình")

    def test_historical_stories_keep_only_family_words(self):
        story = self.story(("mai", "Bạn thân", "linh"), ("linh", "chị gái", "mai"), genre="Tiên hiệp")
        self.assertEqual(story.terms()["linh", "mai"].call, ("chị",))
        self.assertEqual(self.story(("mai", "Bạn thân", "linh"), genre="Cổ đại").terms(), {})

    def test_language(self):
        self.assertTrue(is_vietnamese("Linh khẽ mỉm cười, nhưng nụ cười ấy nhanh chóng biến mất."))
        self.assertFalse(is_vietnamese("She smiled, but the smile faded at the café."))
        self.assertFalse(is_vietnamese(None))


def cast_of(*relations, people=()):
    """relations: (speaker, listener, own, call), with the words of a family."""
    table = {(a, b): Terms(tuple(own.split()), tuple(call.split())) for a, b, own, call in relations}
    return Cast(list(people) or [Person(name) for name in dict.fromkeys(name for pair in table for name in pair)], [], table)


MOTHER = (("Mẹ của Linh", "Linh", "mẹ", "con"), ("Linh", "Mẹ của Linh", "con", "mẹ"))
FRIENDS = (("Mai", "Linh", "mình tớ tôi", "cậu bạn"), ("Linh", "Mai", "mình tớ tôi", "cậu bạn"))


class WordTests(unittest.TestCase):
    def found(self, text, *listener):
        return [word.text for word in personal_words(text, listener)]

    def test_speech(self):
        text = 'Cô nói: "Con về rồi." Bà đáp: “Ừ.”\n– Mẹ đâu? – Hạ hỏi. – Con đói.\nMột câu kể - có gạch.\n'
        self.assertEqual([line.text for line in speech(text)], ["Con về rồi.", "Ừ.", "Mẹ đâu?", "Con đói."])
        self.assertTrue(all(text[line.start:line.end] == line.text for line in speech(text)))

    def test_words_that_address_someone(self):
        for text, expected in (
            ("Chị có thấy em mơ không?", ["chị", "em"]), ("Em gái tôi đi với bạn bè.", ["tôi"]), ("Con mèo của cô ấy đâu?", []),
            ("Con không biết.", ["con"]), ("Hai chị em cô đơn quá, chúng tôi buồn.", []), ("Anh ta nói tiếng Anh.", []),
            ("Mẹ ơi, bà nội đâu?", ["mẹ"]), ("Đừng để bố biết.", []), ("Cháu ngoại bà đây.", []), ("Chị Hoa bảo thế.", []),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.found(text, "Linh"), expected)
        self.assertEqual(self.found("Chị Linh à?", "Linh"), ["chị"])

    def judged(self, cast, *rows):
        lines = [Line(index * 100, text, speaker, listener) for index, (speaker, listener, text) in enumerate(rows)]
        judge(lines, cast)
        return [(sorted({word.text for word in line.wrong}), line.certain) for line in lines]

    def test_mistakes_and_coldness(self):
        cast = cast_of(*MOTHER)
        mother, linh = ("Mẹ của Linh", "Linh"), ("Linh", "Mẹ của Linh")
        # Alone, "chị" and "tôi" can be meant to hurt. Next to "em" they are a mix-up, also in other lines.
        self.assertEqual(self.judged(cast, (*mother, "Chị còn biết đường về à?"), (*linh, "Tôi không về.")), [(["chị"], False), (["tôi"], False)])
        self.assertEqual(self.judged(cast, (*mother, "Chị Linh à?"), (*mother, "Chị có biết không? Em phải mạnh mẽ.")), [(["chị"], True), (["chị", "em"], True)])
        # Between two women, "anh" is someone else. "Chị Tú" is a mistake if Tú is the listener.
        people = [Person("Mai", male=False), Person("Linh", male=False)]
        self.assertEqual(self.judged(cast_of(*FRIENDS, people=people), ("Mai", "Linh", "Anh có hiện lên không?"), ("Mai", "Linh", "Em mơ à?")), [([], False), (["em"], True)])
        people = [Person("Nam", male=True), Person("Tú", male=True)]
        self.assertEqual(self.judged(cast_of(("Nam", "Tú", "mình tớ", "cậu"), people=people), ("Nam", "Tú", "Chị Tú à? Chị ấy đâu? Chị đâu rồi?")), [(["chị"], True)])
        # Someone else inside a sentence is no mistake.
        self.assertEqual(self.judged(cast, (*linh, "Con chỉ nhớ anh thôi."), (*linh, "Đừng nói với chị."), (*linh, "Mẹ ơi, em nhớ anh.")), [([], False), ([], False), (["em"], True)])
        self.assertEqual(self.judged(cast, (*mother, "Mẹ biết cậu thường mơ.")), [(["cậu"], False)])
        # People who are not in the table, and what is no speech, stay out of it.
        self.assertEqual(self.judged(cast, ("Linh", "Mai", "Em về đây."), ("", "", "Em về đây.")), [([], False)] * 2)

    def test_a_younger_child_in_the_family(self):
        mother = ("Mẹ của Linh", "Linh", "Con trông em giúp mẹ nhé.")
        self.assertEqual(self.judged(cast_of(*MOTHER), mother), [(["em"], True)])
        self.assertEqual(self.judged(cast_of(*MOTHER, ("Linh", "Bin", "chị", "em")), mother), [(["em"], False)])


class FakeAI:
    """Answers the three kinds of requests. ``repairs`` maps a line to its rewritten form.

    Blanks are filled in the same way, unless ``fills`` has another form for the line.
    """

    def __init__(self, speakers, repairs=None, fills=None):
        self.speakers, self.repairs, self.fills, self.prompts = speakers, repairs or {}, {**(repairs or {}), **(fills or {})}, []

    async def generate_text(self, prompt, **options):
        self.prompts.append(prompt)
        blank = re.search(r"Câu: “(.+?)”$", prompt, re.M)[1]
        pattern = re.escape(blank).replace("___", r"\w+")
        return {"content": next((f"“{fill}”" for line, fill in self.fills.items() if re.fullmatch(pattern, line)), blank)}

    async def call_with_json_retry(self, prompt, **options):
        self.prompts.append(prompt)
        if "speaker" in prompt:
            return [{"n": str(n), "speaker": a, "listener": b} for n, (a, b) in enumerate(self.speakers, 1)]
        lines = [row.split("Câu: “", 1)[1][:-1] for row in prompt.split("\n") if "Câu: “" in row]
        return {"lines": [{"n": n, "text": self.repairs.get(line, line)} for n, line in enumerate(lines, 1)]}


def suggestion(item):
    """The line the page proposes for an open one."""
    text = item["draft"]
    for word in reversed(item["words"]):
        if word["speaker"] is not None:
            new = item["own"] if word["speaker"] else item["call"]
            text = text[:word["start"]] + (new.capitalize() if text[word["start"]].isupper() else new) + text[word["end"]:]
    return text


class CheckTests(unittest.IsolatedAsyncioTestCase):
    async def test_certain_lines_are_corrected_and_the_rest_is_reported(self):
        text = ('"Chị Linh à?" Mẹ cô hỏi. "Chị có thấy em hay mơ không?"\n"Mẹ ơi, em chỉ... nhớ anh thôi."\n'
                '"Tôi mệt." Linh nói.\nCô "mạnh mẽ" và "em" gái.')
        mother, linh = ("Mẹ Linh", "linh"), ("Linh", "mẹ của Linh")
        ai = FakeAI([mother, mother, linh, linh, ("không phải lời thoại",) * 2], {
            "Chị có thấy em hay mơ không?": "Con có thấy con hay mơ không?",
            "Mẹ ơi, em chỉ... nhớ anh thôi.": "Mẹ ơi, con chỉ... nhớ anh thôi.",
            "Tôi mệt.": "Con mệt.",
        })
        new, report = await check(ai, cast_of(*MOTHER), text)
        self.assertEqual(new, '"Linh à?" Mẹ cô hỏi. "Con có thấy con hay mơ không?"\n"Mẹ ơi, con chỉ... nhớ anh thôi."\n'
                              '"Tôi mệt." Linh nói.\nCô "mạnh mẽ" và "em" gái.')
        self.assertEqual([item["before"] for item in report["fixed"]], ["Chị Linh à?", "Chị có thấy em hay mơ không?", "Mẹ ơi, em chỉ... nhớ anh thôi."])
        issue, = report["issues"]
        self.assertEqual((issue["line"], issue["draft"], issue["words"]), ("Tôi mệt.", "Tôi mệt.", [{"start": 0, "end": 3, "speaker": True}]))
        for item in report["fixed"] + report["issues"]:
            self.assertEqual(new[item["at"]:item["at"] + len(item["line"])], item["line"])
        self.assertEqual(len(ai.prompts), 5)

    async def test_answers_that_change_more_are_rejected(self):
        for answer in ("Con đang giấu gì sau lưng vậy?", "Mẹ đang giấu cái gì, con?", "Anh đang giấu cái gì?", "", None, "Em đang giấu cái gì?"):
            with self.subTest(answer=answer):
                ai = FakeAI([("Mẹ của Linh", "Linh")], {"Em đang giấu cái gì?": answer})
                new, report = await check(ai, cast_of(*MOTHER), '"Em đang giấu cái gì?"')
                self.assertEqual((new, report["fixed"]), ('"Em đang giấu cái gì?"', []))
                self.assertEqual(suggestion(report["issues"][0]), "Em đang giấu cái gì?")

    async def test_only_what_both_answers_say_is_corrected(self):
        repairs = {"Em mệt.": "Tớ mệt.", "Em đi đi, em nhé.": "Cậu đi đi, em nhé.", "Chị ở lại.": "Cậu ở lại.", "Cháu đói.": "Tớ đói."}
        fills = {"Em đi đi, em nhé.": "Cậu đi đi, cậu nhé.", "Chị ở lại.": "Tớ ở lại.", "Cháu đói.": "Không rõ."}
        ai = FakeAI([("Mai", "Linh")] * 4, repairs, fills)
        new, report = await check(ai, cast_of(*FRIENDS), '"Em mệt." "Em đi đi, em nhé." "Chị ở lại." "Cháu đói."')
        # "tớ" is only used to ask: the line gets the usual word.
        self.assertEqual(new, '"Mình mệt." "Cậu đi đi, cậu nhé." "Chị ở lại." "Cháu đói."')
        self.assertEqual([suggestion(item) for item in report["issues"]], ["Cậu ở lại.", "Mình đói."])

    async def test_other_lines_of_the_same_two_people_settle_a_word(self):
        speakers = [("Mai", "Linh")] * 4 + [("Linh", "Mai")]
        text = '"Chị Linh à?" "Chị ngồi đi, chị nhé." "Chị khát không?" "Chị kể đi." "Chị mệt."'
        repairs = {"Chị ngồi đi, chị nhé.": "Cậu ngồi đi, cậu nhé."}
        fills = {"Chị khát không?": "Cậu khát không?", "Chị kể đi.": "Tớ kể đi.", "Chị mệt.": "Tớ mệt."}
        new, report = await check(FakeAI(speakers, repairs, fills), cast_of(*FRIENDS), text)
        self.assertEqual(new, '"Linh à?" "Cậu ngồi đi, cậu nhé." "Cậu khát không?" "Chị kể đi." "Mình mệt."')
        # "Chị" is Linh, also when she speaks. An answer against that leaves only a suggestion.
        self.assertEqual([suggestion(item) for item in report["issues"]], ["Cậu kể đi."])

    async def test_i_and_you_need_no_answer(self):
        cast = cast_of(("Linh", "Hoa", "em", "chị"), ("Hoa", "Linh", "chị", "em"))
        new, report = await check(FakeAI([("Linh", "Hoa")] * 2), cast, '"Tớ về đây, cậu nhé." "Cháu chờ bạn."')
        self.assertEqual(new, '"Em về đây, chị nhé." "Cháu chờ bạn."')
        self.assertEqual([suggestion(item) for item in report["issues"]], ["Cháu chờ chị."])

    async def test_no_request_without_a_reason(self):
        ai = SimpleNamespace(call_with_json_retry=AsyncMock())
        for cast, text in ((cast_of(*MOTHER), '"Con về rồi, mẹ ạ."'), (cast_of(*MOTHER), "Không có lời thoại."), (Cast(), '"Em về rồi."')):
            self.assertEqual((await check(ai, cast, text))[0], text)
        ai.call_with_json_retry.assert_not_called()

    async def test_long_chapters_go_in_parts(self):
        text = "\n\n".join(f'{"Trời mưa rất to. " * 40}\n"Em về rồi {n}."' for n in range(20))
        ai = FakeAI([("Linh", "Mẹ của Linh")] * 30)
        _, report = await check(ai, cast_of(*MOTHER), text)
        asked = [prompt for prompt in ai.prompts if "speaker" in prompt]
        self.assertGreater(len(asked), 1)
        self.assertEqual((report["lines"], len(report["issues"])), (20, 20))
        self.assertTrue(all("[1] \"Em về" in prompt for prompt in asked))
        self.assertIn("Đoạn ngay trước", asked[1])

    async def test_a_failed_check_keeps_the_text(self):
        ai = SimpleNamespace(call_with_json_retry=AsyncMock(side_effect=ValueError("down")))
        text = '"Em về rồi," Linh nói với mẹ bằng giọng rất nhỏ.'
        chapter = Chapter(project_id="p", chapter_number=1)
        db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: None)))
        story = PeopleTests().story()
        original, Story.load = Story.load, AsyncMock(return_value=story)
        try:
            self.assertEqual(await address_check.review(ai, db, None, chapter, "Mẹ Linh gọi. " + text), ("Mẹ Linh gọi. " + text, None))
        finally:
            Story.load = original
        ai.call_with_json_retry.assert_awaited_once()

    def test_stored_report(self):
        report = {"issues": [{"id": "a", "line": "Em về.", "at": 40}, {"id": "b", "line": "Đã sửa.", "at": 0}], "fixed": []}
        content = "Em về. Trời tối. Gió thổi. Em về. Hết."
        chapter = Chapter(content=content, address_check=json.dumps(report))
        self.assertEqual(([item["id"] for item in chapter.address_report["issues"]], chapter.address_issue_count), (["a"], 1))
        self.assertFalse(address_check.resolve(chapter, "b"))
        self.assertTrue(address_check.resolve(chapter, "a", "Con về."))
        self.assertEqual(chapter.content, "Em về. Trời tối. Gió thổi. Con về. Hết.")
        self.assertEqual((chapter.address_issue_count, chapter.address_report["ignored"]), (0, ["Con về."]))
        for stored in (None, "", "{", "[]"):
            self.assertIsNone(Chapter(content="", address_check=stored).address_report)
            self.assertEqual(Chapter(content="", address_check=stored).address_issue_count, 0)


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    """The API with a story about Linh, whose mother has no profile."""

    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.db = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.request = SimpleNamespace(state=SimpleNamespace(user_id="user"))
        content = 'Mẹ Linh đứng ở cửa. "Chị có thấy em hay mơ không?" bà hỏi.\n"Tôi mệt," Linh đáp.'
        self.db.add_all([
            Project(id="p", user_id="user", title="Truyện", description="Một câu chuyện về những giấc mơ dở dang", current_words=20),
            Character(id="linh", project_id="p", name="Linh", age="25", gender="Nữ", is_organization=False),
            Character(id="mai", project_id="p", name="Mai", age="25", gender="女", is_organization=False),
            CharacterRelationship(project_id="p", character_from_id="mai", character_to_id="linh", relationship_name="Bạn thân"),
            Outline(id="o", project_id="p", title="Một", order_index=1, content="Mẹ Linh phát hiện ra bí mật.",
                    structure=json.dumps({"summary": "Mẹ Linh phát hiện ra bí mật. Linh tìm đến Mai.", "characters": ["Linh"]})),
            Chapter(id="c", project_id="p", outline_id="o", chapter_number=1, title="Một", content=content, word_count=20, status="completed"),
        ])
        await self.db.commit()

    async def asyncTearDown(self):
        await self.db.close()
        await self.engine.dispose()

    async def test_table_and_relatives(self):
        table = await api.get_terms("p", self.request, self.db)
        self.assertTrue(table["vietnamese"])
        self.assertEqual([(row["speaker"], row["listener"], row["own"], row["id"]) for row in table["terms"]],
                         [("Linh", "Mai", "mình, tớ, tôi", None), ("Mai", "Linh", "mình, tớ, tôi", None)])
        self.assertEqual(table["relatives"], [{"kin": "mẹ", "owner_id": "linh", "owner": "Linh", "name": "Mẹ của Linh"}])

        update = api.TermsUpdate(speaker_id="mai", listener_id="linh", own=" Tao ,", call="mày, bà", from_chapter=3)
        for _ in range(2):  # the second time changes the same row
            table = await api.set_terms("p", update, self.request, self.db)
        manual = [row for row in table["terms"] if row["id"]]
        self.assertEqual([(row["own"], row["call"], row["from_chapter"]) for row in manual], [("tao", "mày, bà", 3)])
        self.assertEqual(len(table["terms"]), 3)
        self.assertEqual(await export_terms("p", self.db), [{"speaker": "Mai", "listener": "Linh", "from_chapter": 3, "own": "tao", "call": "mày, bà"}])
        self.assertEqual(len((await api.delete_terms(manual[0]["id"], self.request, self.db))["terms"]), 2)
        for wrong in (dict(own=" , "), dict(listener_id="mai"), dict(listener_id="x")):
            with self.assertRaises(HTTPException):
                await api.set_terms("p", update.model_copy(update=wrong), self.request, self.db)

        (await self.db.get(Character, "linh")).origin = "người Pháp"
        table = await api.create_relative("p", api.RelativeCreate(owner_id="linh", kin="mẹ"), self.request, self.db)
        self.assertEqual(await self.db.scalar(select(Character.origin).where(Character.name == "Mẹ của Linh")), "người Pháp")
        self.assertEqual(table["relatives"], [])
        self.assertIn(("Mẹ của Linh", "Linh", "mẹ", "con"), [(row["speaker"], row["listener"], row["own"], row["call"]) for row in table["terms"]])
        with self.assertRaises(HTTPException):
            await api.create_relative("p", api.RelativeCreate(owner_id="linh", kin="mẹ"), self.request, self.db)

    async def test_import(self):
        import_terms("p", [{"speaker": "Mai", "listener": "Linh", "own": "tao", "call": "mày"}, {"speaker": "X", "listener": "Linh", "own": "a", "call": "b"}, {}],
                     {"Mai": "mai", "Linh": "linh"}, self.db)
        await self.db.commit()
        self.assertEqual([item["own"] for item in await export_terms("p", self.db)], ["tao"])

    async def test_check_of_a_stored_chapter(self):
        ai = FakeAI([("Mẹ Linh", "Linh"), ("Linh", "Mẹ Linh")], {"Chị có thấy em hay mơ không?": "Con có thấy con hay mơ không?", "Tôi mệt,": "Con mệt,"})
        response = await api.check_chapter("c", self.request, self.db, ai)
        events = "".join([part if isinstance(part, str) else part.decode() async for part in response.body_iterator])
        self.assertIn("Con có thấy con hay mơ", events)
        result = await api.get_check("c", self.request, self.db)
        self.assertIn('"Con có thấy con hay mơ không?" bà hỏi.\n"Tôi mệt,"', result["content"])
        issue, fixed = result["report"]["issues"][0], result["report"]["fixed"][0]
        self.assertEqual((await self.db.get(Chapter, "c")).address_issue_count, 1)

        result = await api.resolve_line("c", api.LineDecision(id=fixed["id"], text=fixed["before"]), self.request, self.db)
        self.assertIn('"Chị có thấy em hay mơ không?"', result["content"])
        result = await api.resolve_line("c", api.LineDecision(id=issue["id"], text="Con mệt lắm rồi,"), self.request, self.db)
        self.assertTrue(result["content"].endswith('"Con mệt lắm rồi," Linh đáp.'))
        self.assertEqual((result["report"]["issues"], result["report"]["fixed"]), ([], []))
        project = await self.db.get(Project, "p")
        self.assertEqual(project.current_words, result["word_count"])
        with self.assertRaises(HTTPException):
            await api.resolve_line("c", api.LineDecision(id=issue["id"]), self.request, self.db)

        # The next check leaves the accepted lines alone.
        again = FakeAI([])
        events = [part async for part in (await api.check_chapter("c", self.request, self.db, again)).body_iterator]
        self.assertEqual(again.prompts, [])
        self.assertTrue(events)

    async def test_a_chapter_changed_during_the_check_is_kept(self):
        chapter = await self.db.get(Chapter, "c")

        class Slow(FakeAI):
            async def call_with_json_retry(_, prompt, **options):
                async with self.engine.begin() as connection:
                    await connection.execute(text("UPDATE chapters SET content = 'Mới'"))
                return []
        response = await api.check_chapter("c", self.request, self.db, Slow([]))
        events = "".join([part async for part in response.body_iterator])
        self.assertIn("检查期间章节内容已更改", events)
        await self.db.refresh(chapter)
        self.assertEqual((chapter.content, chapter.address_check), ("Mới", None))

    async def test_prompt_of_a_chapter(self):
        project, chapter, outline = [await self.db.get(model, key) for model, key in ((Project, "p"), (Chapter, "c"), (Outline, "o"))]
        token = language.set("vi-VN")
        try:
            one = await OneToOneContextBuilder().build(chapter, project, outline, "user", self.db)
            many = await OneToManyContextBuilder().build(chapter, project, outline, "user", self.db)
        finally:
            language.reset(token)
        for context in (one, many):
            self.assertIn("mẹ của Linh", context.chapter_characters)
            self.assertIn("Mẹ của Linh nói với Linh: xưng “mẹ”, gọi “con”", context.chapter_characters)
        self.assertIn("Mai nói với Linh", one.chapter_characters)


if __name__ == "__main__":
    unittest.main()
