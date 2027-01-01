"""Vietnamese forms of address (xưng hô): what two people call themselves and each other.

Vietnamese has no neutral "I" and "you": a mother says "mẹ" and "con", friends say "mình" and "cậu".
Small models name a relation correctly, but then let a mother say "chị" to her daughter, even with the
rule in the prompt. So the words come from here: from the relation of two characters, their age and
gender, and from what the user has set by hand. The prompt of a chapter lists them, and
address_check.py compares the finished dialogue with them.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.address_term import AddressTerm
from app.models.character import Character
from app.models.relationship import CharacterRelationship
from app.services.prompt_language import label_in

MAX_PEOPLE = 10
MAX_PAIRS = 15

_VIETNAMESE = re.compile("[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
# In these worlds people say ta, ngươi, huynh, nàng... Only the words inside a family are predictable.
_HISTORICAL = re.compile(
    r"cổ đại|cổ trang|tiên hiệp|kiếm hiệp|võ hiệp|tu tiên|tu chân|huyền huyễn|cung đấu|phong kiến|trung cổ"
    r"|triều đại|nhà (?:lý|trần|lê|nguyễn|hồ|đường|tống|minh|thanh)\b|thế kỷ (?:thứ )?(?:1[0-8]|[1-9])\b|仙|武侠|古代|玄幻", re.I)


@dataclass(frozen=True)
class Person:
    name: str
    id: Optional[str] = None
    age: Optional[int] = None
    male: Optional[bool] = None


@dataclass(frozen=True)
class Terms:
    """What a speaker may call themselves (own) and the listener (call). The first word is the usual one."""
    own: tuple[str, ...]
    call: tuple[str, ...]
    # Sure enough to correct a line without asking. Words guessed from age alone are not.
    sure: bool = True
    manual: bool = False

    def allows(self, word: str) -> bool:
        return word in self.own or word in self.call


@dataclass(frozen=True)
class Relative:
    """Someone an outline mentions only by relation, such as "mẹ Linh"."""
    kin: str
    owner: Person

    @property
    def person(self) -> Person:
        return Person(name=f"{self.kin[0].upper()}{self.kin[1:]} của {self.owner.name}", male=_ELDERS[self.kin.split()[0]])


Table = dict[tuple[str, str], Terms]


@dataclass
class Cast:
    """The people of a chapter and how they address each other, by name."""
    people: list[Person] = field(default_factory=list)
    relatives: list[Relative] = field(default_factory=list)
    table: Table = field(default_factory=dict)


# ---------------------------------------------------------------- words of a relation

# Whoever bears the title is male (True) or female (False). "cụ" can be both.
_ELDERS = {"mẹ": False, "má": False, "bố": True, "ba": True, "cha": True, "bà": False, "ông": True, "cụ": None,
           "bác": None, "chú": True, "cô": False, "dì": False, "cậu": True, "mợ": False, "thím": False, "dượng": True}
_PARENTS = {"mẹ", "má", "bố", "ba", "cha"}
_HOSTILE = re.compile(r"thù|địch|đối thủ|tử địch")
_MARTIAL = re.compile(r"^(sư|đồ đệ|đệ tử|chưởng môn|tông chủ|chủ nhân|nô|hoàng|vương|thái tử|phi |công chúa|quân )")
_TEACHER = re.compile(r"^(thầy|cô giáo|giáo viên|giảng viên|gia sư|giáo sư)")
_PUPIL = re.compile(r"^(học trò|học sinh|sinh viên)")
_BOSS = re.compile(r"^(cấp trên|sếp|giám đốc|tổng giám đốc|trưởng phòng|quản lý|chủ tịch|ông chủ|bà chủ)")
_STAFF = re.compile(r"^(cấp dưới|nhân viên|trợ lý|thư ký)")
_FRIEND = re.compile(r"^(bạn|tri kỷ|tri âm)")
_PARTNER = re.compile(r"^(chồng|vợ|người yêu|bạn trai|bạn gái|hôn phu|hôn thê|vị hôn|tình nhân|người tình)")
# Both people in one name: "mẹ con", "bà cháu". The older one bears the title.
_BOTH = re.compile(r"^(mẹ|bố|cha|bà|ông|bác|chú|cô|dì|cậu) (?:con|cháu)$")


def _gap(a: Person, b: Person) -> Optional[int]:
    """How much older b is than a."""
    return b.age - a.age if a.age and b.age else None


def _sibling(person: Person) -> Optional[str]:
    return None if person.male is None else "anh" if person.male else "chị"


def _elder(title: str, sure: bool = True) -> tuple[Terms, Terms]:
    """The younger one's words, then those of the one who bears the title."""
    if title in _PARENTS:
        return Terms(("con",), (title,), sure), Terms((title,), ("con",), sure)
    return Terms(("cháu", "con"), (title,), sure), Terms((title,), ("cháu", "con"), sure)


def _older_sibling(title: str) -> tuple[Terms, Terms]:
    return Terms(("em",), (title,)), Terms((title,), ("em",))


def _by_age(a: Person, b: Person, close: bool) -> Optional[tuple[Terms, Terms]]:
    """Two people without a family tie. Only young friends of the same age and sex have sure words."""
    gap = _gap(a, b)
    if gap is not None and gap < 0:
        pair = _by_age(b, a, close)
        return pair and (pair[1], pair[0])
    title_a, title_b = _sibling(a), _sibling(b)
    if gap is not None and gap >= 20 and title_b:
        aunt = ("chú", "bác", "anh") if b.male else ("cô", "bác", "dì", "chị")
        return (Terms(("cháu", "em", "con", "tôi"), aunt, False),
                Terms((*aunt, "tôi"), ("cháu", "em", "con", "cậu" if a.male else "cô", *([title_a] if title_a else [])), False))
    if gap is not None and gap >= 3 and title_b:
        polite = ("cậu" if a.male else "cô", *([title_a] if title_a else []))
        friends = ("tớ", "cậu", "bạn") if close else ()
        return Terms(("em", "tôi", *friends), (title_b,), False), Terms((title_b, "tôi", *friends), ("em", *polite), False)
    if close and max(a.age or 0, b.age or 0) > 35:
        return (Terms(("tôi",), ("bà" if b.male is False else "ông", "cậu", "bạn", "anh", "chị"), False),
                Terms(("tôi",), ("bà" if a.male is False else "ông", "cậu", "bạn", "anh", "chị"), False))
    if close:
        words = Terms(("mình", "tớ", "tôi"), ("cậu", "bạn", "ông", "bà"), gap is not None and None is not a.male == b.male)
        return words, words
    if gap is not None and gap < 3 and title_a and title_b:
        return (Terms(("tôi", "mình", "em"), (title_b, "cậu", "bạn", "em"), False),
                Terms(("tôi", "mình", "em"), (title_a, "cậu", "bạn", "em"), False))
    return None


def _fits(name: str, a: Person, b: Person) -> bool:
    """Whether b can be the ``name`` of a ("mẹ", "anh trai", "con gái"), as far as age and gender are known."""
    title, gap = name.split()[0], _gap(a, b)
    male = {"trai": True, "gái": False}.get(name.split()[-1], _ELDERS.get(title, {"anh": True, "chị": False}.get(title)))
    if male is not None and b.male is not None and male != b.male:
        return False
    if gap is None or re.search(r"dâu|rể", name):  # a sister-in-law can be older than her "chị"
        return True
    return gap <= 0 if title in ("con", "cháu", "em") else gap >= 0


def _kin(name: str, a: Person, b: Person) -> Optional[tuple[int, tuple[Terms, Terms]]]:
    """The words of a family relation, where b is the ``name`` of a, with the rank of the source."""
    if both := _BOTH.match(name):
        gap = _gap(a, b)
        if gap is None:
            return None
        pair = _elder(both[1])
        return 0, pair if gap > 0 else (pair[1], pair[0])
    if name.startswith(("anh em", "chị em")) or name in ("anh chị em",):
        gap, older = _gap(a, b), None
        if gap:
            older = b if gap > 0 else a
        title = older and _sibling(older)
        if not title:
            return None
        pair = _older_sibling(title)
        return 0, pair if older is b else (pair[1], pair[0])
    if re.match(r"vợ chồng\b", name) or _PARTNER.match(name):
        man, woman = (a, b) if a.male else (b, a)
        if not man.male or woman.male is not False:
            return None
        parted = bool(re.search(r"\bcũ\b|ly hôn|ly thân", name))
        his = Terms(("anh", "tôi") if parted else ("anh",), ("em", "cô") if parted else ("em",), not parted)
        hers = Terms(("em", "tôi") if parted else ("em",), ("anh",), not parted)
        return 1, (his, hers) if man is a else (hers, his)
    title = name.split()[0]
    if title in _ELDERS and not re.match(r"(bố mẹ|cha mẹ|ba má|ông bà|\w+ (chủ|gái|bé|giáo|sĩ|dâu|rể)\b)", name):
        return 0, _elder(title)
    sibling = re.match(r"(anh|chị|em)( (trai|gái|cả|hai|út|ruột|họ|nuôi|kết nghĩa|rể|dâu|cùng|của)\b|$)", name)
    if sibling and title != "em":
        return 0, _older_sibling(title)
    if sibling and _sibling(a):
        pair = _older_sibling(_sibling(a))
        return 1, (pair[1], pair[0])
    if re.match(r"con( (cái|trai|gái|cả|út|ruột|nuôi|riêng|đầu|dâu|rể|của)\b|$)", name) and a.male is not None:
        pair = _elder("bố" if a.male else "mẹ")
        return 1, (pair[1], pair[0])
    if title == "cháu" and a.male is not None:
        if re.search(r"nội|ngoại", name) or (_gap(b, a) or 0) >= 40:
            pair = _elder("ông" if a.male else "bà")
        else:
            titles = ("chú", "bác", "cậu") if a.male else ("cô", "bác", "dì")
            pair = Terms(("cháu", "con"), titles, False), Terms(titles, ("cháu", "con"), False)
        return 2, (pair[1], pair[0])
    return None


def pair_terms(name: str, a: Person, b: Person, historical: bool = False) -> Optional[tuple[int, tuple[Terms, Terms]]]:
    """How a speaks to b and b to a, where b is the ``name`` of a ("mẹ", "bạn thân", "cấp trên").

    Returns the words with their rank: 0 for a title that settles them, higher for weaker evidence.
    None when nothing certain enough is known, such as between enemies.
    """
    # "bạn thân (xa cách hơn)", "em gái, đối thủ": the first part is the relation, the rest a remark.
    name = " ".join(re.split(r"[(（\[,;/]| - ", label_in("vi-VN", (name or "").strip()))[0].lower().split()).strip(" .")
    name = re.sub(r"^người (?=(mẹ|cha|bố|bà|ông|anh|chị|em|con|chồng|vợ)\b)", "", name)
    if not name:
        return None
    titled = name.split()[0] in {*_ELDERS, "anh", "chị", "em", "con", "cháu"} and not _BOTH.match(name)
    if titled and not _fits(name, a, b):
        # Some relations are stored the other way round: a is the mother of b.
        turned = _fits(name, b, a) and _kin(name, b, a)
        return (turned[0], (turned[1][1], turned[1][0])) if turned else None
    if family := _kin(name, a, b):
        return family
    if historical or _HOSTILE.search(name) or _MARTIAL.match(name):
        return None
    for pattern, teaches in ((_TEACHER, b), (_PUPIL, a)):
        if pattern.match(name) and teaches.male is not None:
            title = "thầy" if teaches.male else "cô"
            pupil = Terms(("em", "con", "cháu"), (title,), False)
            teacher = Terms((title, "tôi"), ("em", "con", "cháu"), False)
            return 2, (pupil, teacher) if teaches is b else (teacher, pupil)
    for pattern, boss, staff in ((_BOSS, b, a), (_STAFF, a, b)):
        if pattern.match(name) and (title := _sibling(boss)):
            polite = ("cậu", "anh") if staff.male else ("cô", "chị")
            lower = Terms(("em", "tôi", "cháu"), (title, "chú" if boss.male else "cô", "bác"), False)
            upper = Terms(("tôi", title, "chú" if boss.male else "cô"), ("em", *polite, "cháu"), False)
            return 2, (lower, upper) if boss is b else (upper, lower)
    pair = _by_age(a, b, bool(_FRIEND.match(name)))
    return pair and (3, pair)


# ---------------------------------------------------------------- people in a text

def is_vietnamese(text: Optional[str]) -> bool:
    sample = (text or "")[:4000]
    return len(_VIETNAMESE.findall(sample)) * 30 > len(sample)


def is_historical(project: Any) -> bool:
    return bool(_HISTORICAL.search(f"{project.genre or ''} {project.world_time_period or ''}"))


def to_person(character: Character) -> Person:
    age = re.search(r"\d+", character.age or "")
    gender = (character.gender or "").strip().lower()
    male = True if gender in ("nam", "male", "男") else False if gender in ("nữ", "female", "女") else None
    return Person(character.name, character.id, int(age[0]) if age and int(age[0]) > 0 else None, male)


def short_names(names: Iterable[str]) -> dict[str, str]:
    """The forms a text may use for each name ("Lê Thu Hạ", "Thu Hạ", "Hạ"), without those that fit two people."""
    names = list(dict.fromkeys(names))
    # "Mẹ của Linh" has no shorter form: "Linh" is someone else.
    forms = [(" ".join(name.split()[-size:]), name) for name in names if " của " not in name for size in range(1, len(name.split()))]
    count = Counter(form for form, _ in forms)
    return {**{form: name for form, name in forms if count[form] == 1}, **{name: name for name in names}}


def mentioned(names: Iterable[str], text: str) -> list[str]:
    """The names that occur in a text. A single word counts only as a whole name: "Hà" is also part of "Hà Nội"."""
    first = {}
    for form, name in short_names(names).items():
        if (form == name or " " in form) and (found := re.search(rf"(?<!\w){re.escape(form)}(?!\w)", text)):
            first[name] = min(found.start(), first.get(name, found.start()))
    return sorted(first, key=first.get)


_CERTAIN_KIN = r"mẹ (?:kế|chồng|vợ|nuôi|ruột|đẻ)|mẹ|bố (?:chồng|vợ|dượng|nuôi|ruột)|bố|cha (?:nuôi|dượng|ruột)|cha|bà nội|bà ngoại|ông nội|ông ngoại"
_GONE = r"(?!\s+(?:đã\s+|vừa\s+|mới\s+)?(?:qua đời|quá cố|khuất|chết|mất(?=\s*(?:[,.;!?]|$|khi|từ|vì|năm|sớm|cách|hơn|được|rồi)))\b)"


def relatives_in(text: str, people: Iterable[Person]) -> list[Relative]:
    """Parents and grandparents a text mentions only by relation: "mẹ Linh", "bà nội của Thu Hạ".

    "chồng Minh" or "em gái Linh" can also be the husband or the sister with that name, so those
    words do not count, and neither do relatives who have died.
    """
    by_name = {person.name: person for person in people}
    forms = {form: name for form, name in short_names(by_name).items() if form.split()[0].lower() not in _ELDERS}
    if not forms:
        return []
    names = "|".join(re.escape(form) for form in sorted(forms, key=len, reverse=True))
    found = {}
    for match in re.finditer(rf"(?<!\w)((?i:{_CERTAIN_KIN}))\s+(?:của\s+)?({names})(?!\w){_GONE}", text):
        relative = Relative(match[1].lower(), by_name[forms[match[2]]])
        found.setdefault((relative.kin.split()[0], relative.owner.name), relative)
    return list(found.values())


# ---------------------------------------------------------------- the table of a story

def split_terms(text: Optional[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(word for word in (part.strip().lower() for part in (text or "").split(",")) if word))


class Story:
    """The characters, relations and hand-made words of a project, loaded once."""

    def __init__(self, project: Any, characters: Iterable[Character], relations: Iterable[CharacterRelationship], overrides: Iterable[AddressTerm]):
        self.historical = is_historical(project)
        self.people = {c.id: to_person(c) for c in characters if not c.is_organization}
        self.relations = [r for r in relations if r.character_from_id in self.people and r.character_to_id in self.people]
        self.overrides = [o for o in overrides if o.speaker_id in self.people and o.listener_id in self.people]
        self.words = self._derive()
        # "mẹ Linh" can also be Linh herself, when she is a mother in the story.
        self.mothers = {listener for (_, listener), terms in self.words.items() if terms.call[0] in ("mẹ", "má")}

    @classmethod
    async def load(cls, db: AsyncSession, project: Any) -> "Story":
        async def rows(model):
            return (await db.execute(select(model).where(model.project_id == project.id))).scalars().all()
        return cls(project, await rows(Character), await rows(CharacterRelationship), await rows(AddressTerm))

    def _derive(self) -> Table:
        """The words that follow from the relations, by the ids of speaker and listener."""
        best: dict[tuple[str, str], tuple[int, Terms]] = {}
        for relation in self.relations:
            a, b = self.people[relation.character_from_id], self.people[relation.character_to_id]
            found = a.id != b.id and pair_terms(relation.relationship_name, a, b, self.historical)
            if not found:
                continue
            rank, (to_b, to_a) = found
            for key, terms in (((a.id, b.id), to_b), ((b.id, a.id), to_a)):
                if key not in best or rank < best[key][0]:
                    best[key] = rank, terms
        return {key: terms for key, (_, terms) in best.items()}

    def terms(self, chapter_number: Optional[int] = None) -> Table:
        """The words in use in a chapter, by the ids of speaker and listener.

        What the user has set replaces what follows from the relations, from its chapter on.
        """
        table = dict(self.words)
        for override in sorted(self.overrides, key=lambda o: o.from_chapter or 1):
            if chapter_number is None or (override.from_chapter or 1) <= chapter_number:
                table[override.speaker_id, override.listener_id] = Terms(
                    split_terms(override.own_terms), split_terms(override.call_terms), manual=True)
        return table

    def relatives(self, text: str) -> tuple[list[Relative], list[Person]]:
        """Relatives in a text without a profile, and the characters meant by the others."""
        unknown, known = [], []
        for relative in relatives_in(text, self.people.values()):
            title = relative.kin.split()[0]
            if title == "mẹ" and relative.owner.id in self.mothers:
                continue
            same = next((words for words in ({"bố", "ba", "cha"}, {"mẹ", "má"}) if title in words), {title})
            profile = next((self.people[listener] for (speaker, listener), terms in self.words.items()
                            if speaker == relative.owner.id and terms.call[0] in same), None)
            if profile:
                known.append(profile)
            else:
                unknown.append(relative)
        return unknown, known

    def cast(self, text: str, names: Iterable[str] = (), chapter_number: Optional[int] = None) -> Cast:
        """Who takes part, from a list of names and from the text, and how they address each other."""
        by_name = {person.name: person for person in self.people.values()}
        unknown, known = self.relatives(text)
        wanted = [*(name for name in names if name in by_name), *mentioned(by_name, text), *(person.name for person in known)]
        people = [by_name[name] for name in dict.fromkeys(wanted)][:MAX_PEOPLE]
        inside = {person.id for person in people}
        relatives = [relative for relative in unknown if relative.owner.id in inside]
        table = {(self.people[a].name, self.people[b].name): terms
                 for (a, b), terms in self.terms(chapter_number).items() if {a, b} <= inside}
        for relative in relatives:
            person = relative.person
            to_b, to_a = _elder(relative.kin.split()[0])
            table[relative.owner.name, person.name] = to_b
            table[person.name, relative.owner.name] = to_a
        return Cast([*people, *(relative.person for relative in relatives)], relatives, table)


async def export_terms(project_id: str, db: AsyncSession) -> list[dict]:
    """The words set by hand, with names instead of ids."""
    names = dict((await db.execute(select(Character.id, Character.name).where(Character.project_id == project_id))).all())
    rows = (await db.execute(select(AddressTerm).where(AddressTerm.project_id == project_id))).scalars()
    return [{"speaker": names[row.speaker_id], "listener": names[row.listener_id], "from_chapter": row.from_chapter,
             "own": row.own_terms, "call": row.call_terms} for row in rows if row.speaker_id in names and row.listener_id in names]


def import_terms(project_id: str, terms: Iterable[dict], ids: dict[str, str], db: AsyncSession) -> None:
    rows = {}
    for item in terms:
        speaker, listener, chapter = ids.get(item.get("speaker")), ids.get(item.get("listener")), item.get("from_chapter") or 1
        own, call = (", ".join(split_terms(item.get(key)))[:100] for key in ("own", "call"))
        if speaker and listener and own and call:
            rows[speaker, listener, chapter] = AddressTerm(
                project_id=project_id, speaker_id=speaker, listener_id=listener, from_chapter=chapter, own_terms=own, call_terms=call)
    db.add_all(rows.values())


def prompt_rules(cast: Cast) -> str:
    """The part of a chapter prompt that says how the people in it address each other."""
    def words(speaker: str, listener: str, terms: Terms) -> str:
        return f"{speaker} nói với {listener}: xưng “{terms.own[0]}”, gọi “{terms.call[0]}”"

    lines, done = [], set()
    for (speaker, listener), terms in cast.table.items():
        if (speaker, listener) in done or not terms.own or not terms.call:
            continue
        done |= {(speaker, listener), (listener, speaker)}
        line = words(speaker, listener, terms)
        back = cast.table.get((listener, speaker))
        if back and back.own and back.call:
            line += f". {words(listener, speaker, back)}"
        lines.append(f"- {line}.")
    parts = []
    if cast.relatives:
        parts.append("Người thân có mặt trong chương nhưng chưa có hồ sơ: " + ", ".join(f"{r.kin} của {r.owner.name}" for r in cast.relatives) + ".")
    if lines:
        parts.append("Xưng hô trong lời thoại (bắt buộc, không đổi giữa chừng; có thể gọi bằng tên):\n" + "\n".join(lines[:MAX_PAIRS]))
    return "\n\n".join(parts)
