"""Checks how people address each other in the Vietnamese dialogue of a finished chapter.

Each step goes to whoever is good at it. The model says who speaks to whom, code compares the words
with the table of address_terms.py, and the model says in two ways whom a wrong word means. Code then
puts in the right word, and nothing else in the text can change. Where the two answers differ,
and where a word may be meant that way, such as a mother who coldly says "cô" to her daughter, the line
is left to the user with a suggestion.
"""
import json
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.logger import get_logger
from app.models.outline import Outline
from app.services.address_terms import Cast, Person, Story, Terms, is_vietnamese, short_names

logger = get_logger(__name__)

CHUNK_WORDS = 1200
CHUNK_LINES = 30
REPAIR_LINES = 12
NOT_SPEECH = "không phải lời thoại"

# ---------------------------------------------------------------- words in a line

# Words that, next to these, name someone else or nothing at all: "em gái", "bạn bè", "cô đơn", "tiếng Anh".
_AFTER = {
    "em": "gái|trai|bé|ấy|họ|út|dâu|rể|chồng|vợ|nhỏ",
    "anh": "trai|ấy|ta|em|chàng|hùng|họ|rể|cả|chồng|vợ",
    "chị": "gái|ấy|ta|em|họ|dâu|cả|chồng|vợ",
    "cô": "ấy|ta|gái|bé|giáo|đơn|độc|dâu|nhi|hồn|chủ|nàng|đọng|quạnh",
    "cậu": "ấy|ta|bé|chủ|nhóc|trai|ấm",
    "bạn": "bè|thân|trai|gái|học|hữu|đọc|đời|ấy|đồng|cũ",
    "cháu": "ấy|bé|nội|ngoại|gái|trai|chắt",
}
_BEFORE = {
    "em": "anh|chị|trẻ|đàn|các|hai|mấy|những|đứa",
    "anh": "tiếng|nước|hai|các|những|mấy|đàn",
    "chị": "hai|các|những|mấy|đàn",
    "cô": "các|những|hai|mấy|thầy",
    "cậu": "các|những|hai|mấy",
    "bạn": "người|những|các|một|nhóm|làm|kết|đôi|đám|tình|hai|mấy",
    "cháu": "con|các|những|đứa|bà|ông|hai|mấy",
    "tôi": "chúng|bề|bầy",
    "tớ": "đầy|chúng",
    "con": "hai|các|những|đứa|mấy|sinh|nuôi|đẻ|mẹ|bố|cha|bà",
}
# "con" is also the word for an animal or a thing. It stands for a person before one of these.
_CON_VERB = (r"(?=\s+(?:là|đã|đang|sẽ|không|chẳng|chưa|chỉ|cũng|vẫn|muốn|xin|biết|phải|cần|có|nên|về|đi|hiểu|nghĩ|nhớ|sợ|yêu"
             r"|thương|ạ|à|ơi|đây|lại|vừa|mới|sắp|cứ|hay|từng|tưởng|ghét|ăn|làm|nói|thấy|nghe)\b|\s*[,.!?…]|\s*$)")
_ALWAYS = ("tôi", "tớ", "cháu", "bạn", "em", "cậu")
_AS_SUBJECT = ("anh", "chị", "cô")  # "con nhớ anh": inside a sentence they may mean someone else
_MALE = {"anh": True, "chị": False, "cô": False}
_TITLES = ("ông", "bà", "bác", "chú", "dì", "bố", "mẹ", "ba", "má", "cha", "thím", "mợ")
_WORD = re.compile(
    rf"(?<!\w)(?:(?P<plain>{'|'.join((*_ALWAYS, *_AS_SUBJECT))})(?!\w)|(?P<con>con)(?!\w){_CON_VERB}"
    rf"|(?P<title>{'|'.join(_TITLES)})(?=\s+(?:ơi|à|ạ)\b))", re.I)
_VOCATIVE = re.compile(r"\s+(?:ơi|à|ạ|nhé)\b", re.I)


@dataclass(frozen=True)
class Word:
    start: int
    end: int
    text: str
    opens: bool  # starts a sentence or calls out to someone: it means the speaker or the listener


@dataclass
class Line:
    start: int
    text: str
    speaker: str = ""
    listener: str = ""
    wrong: list[Word] = field(default_factory=list)
    certain: bool = False

    @property
    def end(self) -> int:
        return self.start + len(self.text)


def speech(text: str) -> list[Line]:
    """What stands in quotation marks, and what follows a dash at the start of a paragraph."""
    lines = []
    for paragraph in re.finditer(r"[^\n]+", text):
        body, at = paragraph[0], paragraph.start()
        quoted = [Line(at + match.start(1), match[1]) for match in re.finditer(r'["“«]([^"“”«»]+)["”»]', body)]
        if not quoted and (dash := re.match(r"\s*[–—-]\s*", body)):
            # "– Con về rồi. – Hạ nói. – Mẹ đâu?": speech and narration take turns.
            at += dash.end()
            for index, part in enumerate(re.split(r"(\s[–—-]\s)", body[dash.end():])):
                if index % 4 == 0 and part.strip():
                    quoted.append(Line(at, part.rstrip()))
                at += len(part)
        lines += quoted
    return lines


def personal_words(text: str, listener: Iterable[str] = ()) -> list[Word]:
    """The words of a line that address someone. ``listener`` holds the names the listener goes by."""
    found = []
    for match in _WORD.finditer(text):
        word = match[0].lower()
        before = re.search(r"(\w+)\s+$", text[:match.start()])
        after = re.match(r"\s+(\w+)", text[match.end():])
        if before and re.fullmatch(_BEFORE.get(word, "(?!)"), before[1].lower()):
            continue
        if after and re.fullmatch(_AFTER.get(word, "(?!)"), after[1].lower()):
            continue
        # "chị Linh" is the listener only when Linh is.
        if after and after[1][0].isupper() and not any(after[1] == name.split()[0] for name in listener):
            continue
        opens = not text[:match.start()].strip() or bool(re.search(r"[,.!?…;:]\s*$", text[:match.start()])) \
            or bool(_VOCATIVE.match(text, match.end()))
        found.append(Word(match.start(), match.end(), word, opens))
    return found


def _names_of(name: str) -> list[str]:
    return [] if " của " in name else [form for form, _ in short_names([name]).items()]


def judge(lines: Iterable[Line], cast: Cast) -> None:
    """Mark the wrong words of each line, and the lines where they cannot be meant that way."""
    pairs = defaultdict(list)
    male = {person.name: person.male for person in cast.people}
    for line in lines:
        if (line.speaker, line.listener) in cast.table:
            pairs[line.speaker, line.listener].append(line)
    for (speaker, listener), group in pairs.items():
        terms = cast.table[speaker, listener]

        def someone_else(line: Line, word: Word) -> bool:
            """Between two women, "anh" is a third person."""
            return word.text in _MALE and not _before_name(line.text, word) and \
                all(male.get(name) is (not _MALE[word.text]) for name in (speaker, listener))

        words = [[word for word in personal_words(line.text, _names_of(listener))
                  if not terms.allows(word.text) and not someone_else(line, word)] for line in group]
        opening = {word.text for found in words for word in found if word.opens}
        for line, found in zip(group, words):
            line.wrong = [word for word in found if word.text not in _AS_SUBJECT or word.text in opening]

        to_younger = terms.call[0] in ("con", "cháu", "em")
        cold = () if terms.manual else ("tôi", "cậu", *_AS_SUBJECT) if to_younger else ("tôi",)
        # "Con trông em nhé": in a family with a younger child, "em" can be that child.
        has_younger = any(other.call and other.call[0] == "em" for (one, _), other in cast.table.items() if one in (speaker, listener))

        def deliberate(word: Word) -> bool:
            return word.text in cold or word.text in _TITLES or (word.text == "em" and has_younger and "em" not in opening)

        # A word next to a plain mistake is a mistake too: "Chị có thấy em mơ không?", said by a mother.
        confused = {word.text for line in group if not all(map(deliberate, line.wrong)) for word in line.wrong}
        for line in group:
            line.certain = terms.sure and any(word.text in confused for word in line.wrong)


# ---------------------------------------------------------------- requests to the model

def _describe(person: Person) -> str:
    about = [text for text in ({True: "nam", False: "nữ"}.get(person.male), person.age and f"{person.age} tuổi") if text]
    return f"{person.name} ({', '.join(about)})" if about else person.name


def _speaker_prompt(context: str, text: str, count: int, cast: Cast) -> str:
    example = json.dumps([{"n": n, "speaker": "…", "listener": "…"} for n in range(1, min(count, 2) + 1)], ensure_ascii=False)
    return f"""Trong đoạn truyện dưới đây, một số câu trong ngoặc kép hoặc sau gạch ngang có số [n]. Với từng số, cho biết ai nói (speaker) và nói với ai (listener). Dựa vào lời dẫn quanh câu và mạch đối đáp, không dựa vào từ xưng hô trong câu vì chúng có thể sai. Chữ trích dẫn, ý nghĩ hoặc chữ nhấn mạnh thì ghi “{NOT_SPEECH}” ở cả hai ô. Chỉ dùng tên trong danh sách, người ngoài danh sách thì ghi “người khác”.

Người trong truyện: {"; ".join(_describe(person) for person in cast.people)}

{f"Đoạn ngay trước (chỉ để tham khảo):{chr(10)}{context}{chr(10)}{chr(10)}" if context else ""}Đoạn truyện:
{text}

Chỉ trả về một mảng JSON đủ {count} phần tử, theo mẫu, không lời dẫn:
{example}"""


def _repair_prompt(rows: list[str]) -> str:
    return """Sửa từ xưng hô trong các câu thoại dưới đây cho đúng người nói và người nghe. Chỉ thay từ xưng hô chỉ người nói hoặc người nghe, giữ nguyên mọi chữ khác. Từ chỉ người thứ ba (ông, bố, chồng đã mất…) giữ nguyên. Câu đã đúng thì chép lại y nguyên.

""" + "\n".join(rows) + """

Chỉ trả về một mảng JSON đủ các câu theo mẫu, text là câu đã sửa, không lời dẫn:
[{"n": 1, "text": "…"}]"""


def _resolve(answer: Any, names: dict[str, str]) -> str:
    """The name in the cast that an answer stands for, or nothing."""
    key = str(answer or "").strip().lower()
    return names.get(key) or names.get(key.replace(" của ", " ")) or ""


async def _ask(ai_service: Any, prompt: str, **options) -> list[dict]:
    reply = await ai_service.call_with_json_retry(
        prompt=prompt, temperature=0.1, max_retries=2, auto_mcp=False, think=False, **options,
    )
    if isinstance(reply, dict):  # {"lines": [...]}, or a single item
        reply = next((value for value in reply.values() if isinstance(value, list)), [reply])
    return [item for item in reply if isinstance(item, dict)]


def _number(item: dict) -> int:
    try:
        return int(item.get("n"))
    except (TypeError, ValueError):
        return 0


def _chunks(text: str, lines: list[Line]) -> Iterable[tuple[str, str, list[Line]]]:
    """Parts of a chapter short enough for one request, with the lines to ask about numbered in them."""
    paragraphs = [(match.start(), match.end()) for match in re.finditer(r"[^\n]+", text)]
    inside = {span: [line for line in lines if span[0] <= line.start < span[1]] for span in paragraphs}
    part: list[tuple[int, int]] = []
    for index, span in enumerate(paragraphs):
        part.append(span)
        last = index == len(paragraphs) - 1
        full = len(text[part[0][0]:span[1]].split()) >= CHUNK_WORDS or sum(len(inside[s]) for s in part) >= CHUNK_LINES
        if not (last or full):
            continue
        asked = [line for s in part for line in inside[s]]
        if asked:
            marked, at = [], part[0][0]
            for number, line in enumerate(asked, 1):
                # The mark goes in front of the opening quotation mark.
                cut = line.start - 1 if text[line.start - 1:line.start] in '"“«' and line.start else line.start
                marked += [text[at:cut], f"[{number}] "]
                at = cut
            first = index - len(part) + 1
            context = "\n".join(text[a:b].strip() for a, b in paragraphs[max(0, first - 2):first])
            yield context, "".join(marked) + text[at:span[1]], asked
        part = []


async def _find_speakers(ai_service: Any, text: str, lines: list[Line], cast: Cast, **options) -> None:
    names = {form.lower(): name for form, name in short_names(person.name for person in cast.people).items()}
    names.update({person.name.lower().replace(" của ", " "): person.name for person in cast.people})
    for context, part, asked in _chunks(text, lines):
        for item in await _ask(ai_service, _speaker_prompt(context, part, len(asked), cast), **options):
            number = _number(item)
            if 1 <= number <= len(asked):
                line = asked[number - 1]
                line.speaker, line.listener = _resolve(item.get("speaker"), names), _resolve(item.get("listener"), names)


# ---------------------------------------------------------------- repairs

def _same_case(old: str, new: str) -> str:
    return new[:1].upper() + new[1:] if old[:1].isupper() else new


def _replace(text: str, words: dict[int, tuple[int, str]]) -> str:
    """Put other words in a text. ``words`` maps the start of a word to its end and the new word."""
    for start, (end, word) in sorted(words.items(), reverse=True):
        text = text[:start] + _same_case(text[start:end], word) + text[end:]
    return text


def _before_name(text: str, word: Word) -> Optional[re.Match]:
    """The space before a name that follows a word: "Chị Linh à?"."""
    name = re.match(r"\s+(?=(\w))", text[word.end:])
    return name if name and name[1].isupper() else None


def _drop_titles(line: Line, terms: Terms) -> str:
    """"Chị Linh à?" becomes "Linh à?" where a bare name is fine, otherwise the title is replaced."""
    text = line.text
    for word in reversed(line.wrong):
        if space := _before_name(line.text, word):
            if terms.call[0] in ("con", "cháu", "em", "cậu"):
                text = text[:word.start] + text[word.end + space.end():]
            else:
                text = _replace(text, {word.start: (word.end, terms.call[0])})
    return text


def _read(text: str, wrong: list[Word], answer: Any, own: str, call: str) -> dict[int, bool]:
    """What an answer puts in the place of the wrong words: whether each means the speaker.

    Empty if anything else was changed. Words the model left alone are missing.
    """
    old, new = list(re.finditer(r"\w+", text)), re.findall(r"\w+", str(answer or ""))
    if len(old) != len(new):
        return {}
    places, found = {word.start for word in wrong}, {}
    for match, word in zip(old, new):
        if match[0].lower() != word.lower():
            if match.start() not in places or word.lower() not in (own, call):
                return {}
            found[match.start()] = word.lower() == own
    return found


# These always mean the speaker (True) or the listener.
_FIXED = {"tôi": True, "tớ": True, "cậu": False, "bạn": False}


@dataclass
class Repair:
    """A wrong line without needless titles, the words still to replace in it, and whom each means."""
    draft: str
    words: list[Word]
    terms: Terms
    speaker: dict[int, bool] = field(default_factory=dict)  # by the start of a word: whether it means the speaker
    certain: bool = False

    @property
    def text(self) -> str:
        return _replace(self.draft, {word.start: (word.end, (self.terms.own if self.speaker[word.start] else self.terms.call)[0])
                                     for word in self.words if word.start in self.speaker})


async def _repair(ai_service: Any, lines: list[Line], cast: Cast, **options) -> dict[int, Repair]:
    """Better versions of the wrong lines, by position.

    The model says in two ways whom a wrong word means. Rewriting the line, it often leaves the word alone.
    Filling a blank, it always answers, but less reliably: in trials with qwen3:8b (31 lines) it was right
    for 23 lines, and for all 14 where the rewritten line did not contradict it. Where that settles nothing,
    the other lines between these two people do: in Vietnamese, "em" or "chị" stays with one of them,
    whoever speaks.
    """
    drafts, rest = {}, {}
    for line in lines:
        terms = cast.table[line.speaker, line.listener]
        draft = drafts[line.start] = _drop_titles(line, terms)
        flagged = {word.text for word in line.wrong}
        rest[line.start] = [word for word in personal_words(draft, _names_of(line.listener))
                            if word.text in flagged and not terms.allows(word.text)]

    def words_of(line: Line) -> tuple[str, str]:
        terms = cast.table[line.speaker, line.listener]
        # "mình" can also mean the listener or both, which confuses the model.
        return "tớ" if terms.own[0] == "mình" and "tớ" in terms.own else terms.own[0], terms.call[0]

    def describe(line: Line, text: str) -> str:
        own, call = words_of(line)
        return (f"{line.speaker} nói với {line.listener}. {line.speaker} tự xưng “{own}”, "
                f"gọi {line.listener} là “{call}”. Câu: “{text}”")

    asked = [line for line in lines if rest[line.start]]
    rewritten = {}
    for first in range(0, len(asked), REPAIR_LINES):
        part = asked[first:first + REPAIR_LINES]
        rows = [f"{number}. {describe(line, drafts[line.start])}" for number, line in enumerate(part, 1)]
        for item in await _ask(ai_service, _repair_prompt(rows), **options):
            if 1 <= _number(item) <= len(part):
                line = part[_number(item) - 1]
                rewritten[line.start] = _read(drafts[line.start], rest[line.start], item.get("text"), *words_of(line))

    filled = {}
    for line in asked:
        draft, wrong = drafts[line.start], rest[line.start]
        blank = describe(line, _replace(draft, {word.start: (word.end, "___") for word in wrong}))
        reply = await ai_service.generate_text(
            prompt=f"{blank}\n\nĐiền từ xưng hô đúng vào các chỗ trống ___, giữ nguyên các chữ khác. Chỉ viết câu đã điền.",
            temperature=0.1, auto_mcp=False, think=False, **options)
        answer = _read(draft, wrong, reply.get("content"), *words_of(line))
        filled[line.start] = answer if len(answer) == len(wrong) else {}

    # Whom a word means, by the two people and the word. Only clear evidence can correct a line.
    votes, clear = defaultdict(Counter), defaultdict(Counter)

    def vote(line: Line, text: str, speaker: bool, weight: int) -> None:
        key, person = (frozenset((line.speaker, line.listener)), text), line.speaker if speaker else line.listener
        votes[key][person] += weight
        if weight > 1:
            clear[key][person] += 1

    for line in lines:
        for word in line.wrong:
            if _before_name(line.text, word):  # "Chị Linh à?" shows who is called "chị"
                vote(line, word.text, False, 3)
        for word in rest[line.start]:
            if word.start in rewritten.get(line.start, {}):
                vote(line, word.text, rewritten[line.start][word.start], 2)
            # Between friends the model fills in "tớ" nearly everywhere, which says nothing.
            if word.start in filled.get(line.start, {}) and not (filled[line.start][word.start] and words_of(line)[0] == "tớ"):
                vote(line, word.text, filled[line.start][word.start], 1)

    result = {}
    for line in lines:
        repair = result[line.start] = Repair(drafts[line.start], rest[line.start], cast.table[line.speaker, line.listener], certain=line.certain)
        if not repair.words:
            continue
        first, second = rewritten.get(line.start, {}), filled[line.start]
        agreed = bool(first and second) and all(second[start] == speaker for start, speaker in first.items())
        known = []
        for word in repair.words:
            key = frozenset((line.speaker, line.listener)), word.text
            if word.text in _FIXED:
                repair.speaker[word.start] = _FIXED[word.text]
                known.append(True)
            elif not agreed and votes[key]:
                repair.speaker[word.start] = votes[key].most_common(1)[0][0] == line.speaker
                known.append(len(clear[key]) == 1 and max(clear[key].values()) >= 2 and second.get(word.start) == repair.speaker[word.start])
            elif agreed:
                repair.speaker[word.start] = second[word.start]
                known.append(True)
            else:  # nothing but "tớ" from the blanks: between friends, a wrong word is more often the listener
                if words_of(line)[0] == "tớ":
                    repair.speaker[word.start] = False
                known.append(False)
        repair.certain = line.certain and all(known)
    return result


# ---------------------------------------------------------------- the check of a chapter

def _entry(source: Line, at: int, terms: Terms, **values) -> dict:
    return {"id": uuid.uuid4().hex[:12], "at": at, "speaker": source.speaker, "listener": source.listener,
            "own": terms.own[0], "call": terms.call[0], **values}


async def check(ai_service: Any, cast: Cast, text: str, ignored: Iterable[str] = (), **options) -> tuple[str, dict]:
    """Returns the corrected text and a report: the lines that were corrected, and those left to the user.

    ``ignored`` holds lines the user has already accepted as they are.
    """
    ignored = [line for line in ignored if line in text]
    report = {"checked_at": datetime.now().isoformat(timespec="seconds"), "pairs": len(cast.table), "lines": 0,
              "fixed": [], "issues": [], "ignored": ignored}
    usable = {pair: terms for pair, terms in cast.table.items() if terms.own and terms.call}
    lines = [line for line in speech(text) if line.text not in ignored and any(
        not terms.allows(word.text) for (_, listener), terms in usable.items() for word in personal_words(line.text, _names_of(listener)))]
    if not lines:
        return text, report
    cast = Cast(cast.people, cast.relatives, usable)
    await _find_speakers(ai_service, text, lines, cast, **options)
    judge(lines, cast)
    report["lines"] = len(lines)
    wrong = [line for line in lines if line.wrong]
    if not wrong:
        return text, report
    repaired = await _repair(ai_service, wrong, cast, **options)

    parts, end, shift = [], 0, 0
    for line in wrong:
        repair = repaired[line.start]
        if repair.certain:
            parts += [text[end:line.start], repair.text]
            report["fixed"].append(_entry(line, line.start + shift, repair.terms, before=line.text, line=repair.text))
            end, shift = line.end, shift + len(repair.text) - len(line.text)
        else:
            words = [{"start": word.start, "end": word.end, "speaker": repair.speaker.get(word.start)} for word in repair.words]
            report["issues"].append(_entry(line, line.start + shift, repair.terms, line=line.text, draft=repair.draft, words=words))
    logger.info(f"🗣️ 称呼检查: {len(lines)} 句，自动修正 {len(report['fixed'])} 句，待确认 {len(report['issues'])} 句")
    return "".join(parts) + text[end:], report


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        value = value.values()
    elif isinstance(value, str):
        return [value]
    elif not isinstance(value, (list, tuple)):
        return []
    return [text for item in value for text in _strings(item)]


def outline_text(chapter: Any, outline: Optional[Outline]) -> str:
    """Everything the plan of a chapter says, as plain text. Its own plan comes before an outline for several chapters."""
    for source in (chapter.expansion_plan, outline and outline.structure):
        try:
            if parts := list(_strings(json.loads(source or "null"))):
                return "\n".join(parts)
        except ValueError:
            pass
    return (outline and outline.content) or ""


async def review(ai_service: Any, db: AsyncSession, project: Any, chapter: Any, text: str, **options) -> tuple[str, Optional[str]]:
    """Check a chapter that was just written. Returns its text and the report to store with it.

    A failed check costs nothing but the check: the text comes back as it was, without a report.
    """
    try:
        return await run(ai_service, db, project, chapter, text, **options)
    except Exception as e:
        logger.warning(f"⚠️ 称呼检查失败，保留原文: {e}")
        return text, None


async def run(ai_service: Any, db: AsyncSession, project: Any, chapter: Any, text: str, **options) -> tuple[str, Optional[str]]:
    """Like ``review``, but a failure is raised."""
    if not is_vietnamese(text):
        return text, None
    where = [Outline.id == chapter.outline_id] if chapter.outline_id else [
        Outline.project_id == chapter.project_id, Outline.order_index == chapter.chapter_number]
    outline = (await db.execute(select(Outline).where(*where).limit(1))).scalar_one_or_none()
    story = await Story.load(db, project)
    cast = story.cast(f"{outline_text(chapter, outline)}\n{text}", chapter_number=chapter.chapter_number)
    accepted = (chapter.address_report or {}).get("ignored", ())
    text, report = await check(ai_service, cast, text, accepted, **options)
    return text, json.dumps(report, ensure_ascii=False)


# ---------------------------------------------------------------- the stored report

def resolve(chapter: Any, item_id: str, text: Optional[str] = None) -> bool:
    """Settle a reported line: replace it with a text, or keep it as it is. Returns whether it was there.

    Undoing a correction is the same with a corrected line and its original text.
    """
    report = chapter.address_report or {"issues": [], "fixed": []}
    item = next((item for item in report["issues"] + report["fixed"] if item["id"] == item_id), None)
    if not item:
        return False
    for kind in ("issues", "fixed"):
        report[kind] = [other for other in report[kind] if other is not item]
    line = item["line"] if text is None else text.strip()
    if line != item["line"]:
        # The same words can occur twice: take the place closest to where the line was.
        places = [match.start() for match in re.finditer(re.escape(item["line"]), chapter.content)]
        at = min(places, key=lambda place: abs(place - item["at"]))
        chapter.content = chapter.content[:at] + line + chapter.content[at + len(item["line"]):]
        for other in report["issues"] + report["fixed"]:
            if other["at"] > at:
                other["at"] += len(line) - len(item["line"])
    if line and line not in report["ignored"]:
        report["ignored"].append(line)  # the next check does not ask again
    chapter.address_check = json.dumps(report, ensure_ascii=False)
    return True
