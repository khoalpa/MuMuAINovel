"""The details every generated character needs, and a follow-up request for those a reply leaves out.

Small models sometimes drop the age or gender of supporting characters, whatever the prompt says.
Every flow that saves generated characters goes through here first.
"""
import json
import re
from collections import Counter
from typing import Any, Iterable

from app.logger import get_logger
from app.services.json_helper import as_text
from app.services.prompt_language import localized, tr

logger = get_logger(__name__)

DETAILS = ("age", "gender", "personality", "background", "appearance")
# What the examples in the prompts show in place of a value, and how models write "no value".
_BLANK = {"", "0", "…", "...", "none", "null"}
# What the follow-up request may use to work out the missing details.
_KNOWN = ("name", "role_type", "origin", *DETAILS, "traits", "relationships_array", "relationships", "relationships_text")

# qwen3:8b often gives little girls "mái tóc vàng óng", whatever the prompt says about their origin.
_DARK_HAIRED = re.compile(
    r"(?:(?:người|dân)\s+)?(?:gốc\s+)?(?:việt(?: nam)?|kinh|hoa|hán|trung quốc|đài loan|hồng kông|nhật(?: bản)?|hàn(?: quốc)?|"
    r"triều tiên|thái(?: lan)?|lào|campuchia|khmer|châu á|á đông|đông á|đông nam á)", re.I)
_FAIR_HAIR = re.compile(
    r"\b(tóc(?: (?:dài|ngắn|dày|mượt|mềm|xoăn|thẳng|tơ|có|màu))*) (?:vàng|bạch kim|đỏ|hung)\b"
    r"(?: (?:hoe|nhạt|kim|ươm|rực|hung|cam|cháy|mật ong|bạch kim)\b)*( óng\b)?(?: (?:vì|do) nắng\b)?", re.I)
_LIGHT_EYES = re.compile(
    r"(?<!quầng )\b(mắt(?: (?:to|tròn|sáng|long lanh|có|màu))*)(?: trong)? xanh\b(?! xao)"
    r"(?: (?:biếc|lam|lục|lơ|ngọc|nhạt|thẳm|dương|nước biển|lá cây|da trời)\b)*", re.I)
_DYED = re.compile(r"nhuộm|tẩy tóc|tóc giả|áp tròng|\blens\b", re.I)


def _text(value: Any) -> str:
    text = (as_text(value) or "").strip()
    return "" if text.lower() in _BLANK else text


def _clean(data: dict) -> None:
    """Store the details as text, and remove the blank ones so that they are not saved as "None"."""
    for field in DETAILS:
        text = _text(data.pop(field, None))
        if field in ("age", "gender"):
            text = text[:50]  # the size of the database columns
        if field == "gender":
            text = text[:1].upper() + text[1:]
        if text:
            data[field] = text


def _missing(person: dict) -> list[str]:
    return [field for field in DETAILS if field not in person]


def incomplete(characters: Any) -> list[dict]:
    """Clean generated characters in place and return the people who still lack a detail."""
    people = [item for item in characters if isinstance(item, dict) and not item.get("is_organization")]
    for person in people:
        _clean(person)
    return [person for person in people if _missing(person)]


def _same(origin: str | None) -> str:
    """ "Việt Nam" and "Người Việt Nam" are one origin."""
    return (origin or "").strip().casefold().removeprefix("người ")


def settle_origins(project: Any, characters: Any) -> None:
    """Keep the origin only with characters who differ from the others of the story.

    A story without an origin gets the one that most of its first characters share, so that
    its later characters follow it. One new character says too little about a story.
    """
    people = []
    for item in characters if isinstance(characters, list) else []:
        if isinstance(item, dict):
            origin = " ".join(_text(item.pop("origin", None)).split())[:100]
            # Small models also copy the label that stands for a missing value.
            if origin and not item.get("is_organization") and origin != tr("未设定"):
                item["origin"] = origin
                people.append(item)
    if not (project.people_origin or "").strip():
        common = Counter(_same(person["origin"]) for person in people).most_common(1)
        if common and common[0][1] > 1:
            project.people_origin = next(p["origin"] for p in people if _same(p["origin"]) == common[0][0])
    default = _same(project.people_origin)
    for person in people:
        if _same(person["origin"]) == default:
            del person["origin"]


def correct_colors(project: Any, characters: Any, asked: str | None = "") -> None:
    """Give generated East and Southeast Asian people black hair and brown eyes in Vietnamese descriptions.

    The picture follows the colors in the description, not the origin. Dyed hair and contact lenses
    stay, and nothing changes when ``asked``, the words of the author, already has such colors.
    """
    if any(pattern.search(asked or "") for pattern in (_FAIR_HAIR, _LIGHT_EYES, _DYED)):
        return
    for person in characters if isinstance(characters, list) else []:
        if not isinstance(person, dict) or person.get("is_organization"):
            continue
        looks = _text(person.get("appearance"))
        if looks and _DARK_HAIRED.fullmatch(_text(person.get("origin")) or (project.people_origin or "").strip()):
            person["appearance"] = "".join(
                part if _DYED.search(part) else _LIGHT_EYES.sub(r"\1 nâu", _FAIR_HAIR.sub(r"\1 đen\2", part))
                for part in re.split(r"(?<=[.!?;\n])", looks)
            )


def identity(role: str | None, age: Any, gender: Any, origin: Any = None) -> str:
    """Role, age, gender and own origin for a list of characters, so that new relatives fit them."""
    age, gender, origin = _text(age), _text(gender), _text(origin)
    parts = [role, age and tr("  年龄: {0}", age).strip(), gender and tr("  性别: {0}", gender).strip(),
             origin and tr("  族裔: {0}", origin).strip()]
    return tr("、").join(part for part in parts if part)


def _line(character: Any) -> str:
    """One generated (dict) or saved character in a list of other characters."""
    get = character.get if isinstance(character, dict) else lambda field: getattr(character, field, None)
    return f"- {get('name')}: {identity(get('role_type'), get('age'), get('gender'), get('origin'))}"


def _rules(fields: Iterable[str]) -> str:
    rules = {
        "age": localized(
            "age là một số nguyên từ 1 trở lên, hợp với vai trò, nghề và quan hệ; thông tin đã có nhắc tuổi thì dùng đúng tuổi đó.",
            "age is a whole number from 1 up that suits the role, job and relationships; if the known details mention an age, use that age.",
            "age 为不小于1的整数，符合角色定位、职业和人际关系；已有信息提到年龄时必须使用该年龄。",
        ),
        "gender": localized(
            "gender là đúng một trong ba chữ Nam, Nữ, Khác, suy từ tên, cách gọi và quan hệ.",
            "gender is exactly one of Male, Female or Other, judged from the name, pronouns and relationships.",
            "gender 只能是 男、女、其他 之一，根据姓名、称呼和人际关系判断。",
        ),
        "personality": localized(
            "personality viết 2–3 câu: tính nổi bật, nhược điểm, thói quen hoặc cách nói chuyện.",
            "personality takes 2–3 sentences: leading trait, flaw, habit or way of speaking.",
            "personality 写2-3句：突出性格、缺点、习惯或说话方式。",
        ),
        "background": localized(
            "background viết 3–4 câu: gia đình, việc đã trải qua, hoàn cảnh hiện tại, điều đang muốn.",
            "background takes 3–4 sentences: family, what they have been through, present situation, what they want.",
            "background 写3-4句：家庭、经历、现状、目前的愿望。",
        ),
        "appearance": localized(
            "appearance viết 2–3 câu: vóc dáng, gương mặt, mái tóc, quần áo thường mặc và một dấu hiệu dễ nhận ra; màu tóc, mắt và da tự nhiên theo nguồn gốc của nhân vật.",
            "appearance takes 2–3 sentences: build, face, hair, usual clothes and one recognizable mark; natural hair, eye and skin color follow the character's origin.",
            "appearance 写2-3句：体型、面容、发型、常穿的衣着和一个易于辨认的特征；天生的发色、瞳色和肤色符合角色的族裔。",
        ),
    }
    return " ".join(rules[field] for field in DETAILS if field in fields)


def _request(project: Any, people: list[dict], others: list[str]) -> str:
    known = [{key: person[key] for key in _KNOWN if person.get(key)} for person in people]
    example = [
        {"name": person.get("name") or "…", **{field: 0 if field == "age" else "…" for field in _missing(person)}}
        for person in people
    ]
    template = localized(
        "Bổ sung thông tin còn thiếu của các nhân vật trong truyện “{title}”. Chỉ viết những trường có trong mẫu ở cuối, không đổi thông tin đã có. {rules}\n\n"
        "Thể loại: {genre}\nThời đại: {period}\nNguồn gốc nhân vật: {origin}\nCác nhân vật khác:\n{others}\nThông tin đã có: {known}\n\n"
        "Chỉ trả về một mảng JSON hợp lệ theo mẫu, không dùng Markdown hoặc lời dẫn. Giữ nguyên name và tên trường. "
        "Thay dấu … và số 0 bằng giá trị hợp với riêng từng nhân vật, viết bằng tiếng Việt.\n{example}",
        "Supply the details missing from these characters of the story “{title}”. Write only the fields shown in the example at the end and leave the known details as they are. {rules}\n\n"
        "Genre: {genre}\nTime period: {period}\nOrigin of the characters: {origin}\nOther characters:\n{others}\nKnown details: {known}\n\n"
        "Return only a valid JSON array shaped like the example, without Markdown or commentary. Keep name and the field names. "
        "Replace every … and 0 with a value that fits that particular character, in English.\n{example}",
        "补全小说《{title}》中以下角色缺少的信息。只填写末尾示例中的字段，不要改动已有信息。{rules}\n\n"
        "类型：{genre}\n时间背景：{period}\n人物族裔：{origin}\n其他角色：\n{others}\n已有信息：{known}\n\n"
        "只返回与示例结构一致的JSON数组，不要markdown或说明。保持 name 和字段名不变，"
        "把 … 和 0 替换为符合该角色的内容。\n{example}",
    )
    return template.format(
        title=project.title,
        rules=_rules({field for person in people for field in _missing(person)}),
        genre=project.genre or "-",
        period=project.world_time_period or "-",
        origin=project.people_origin or "-",
        others="\n".join(others) or "-",
        known=json.dumps(known, ensure_ascii=False),
        example=json.dumps(example, ensure_ascii=False, indent=2),
    )


async def fill_missing_details(ai_service: Any, project: Any, characters: Any, existing: Iterable = (), **options) -> None:
    """Ask once more for the details that generated characters lack, and add them in place.

    Details the characters already have are never replaced. When the request fails, the
    characters stay as they were: a blank age must not cost the user the whole generation.
    ``existing`` holds the characters made earlier, ``options`` the provider and model to use.
    """
    people = incomplete(characters)
    if not people:
        return
    logger.warning(f"⚠️ 角色信息不完整，正在补全: { {person.get('name'): _missing(person) for person in people} }")
    others = [_line(c) for c in existing if not (c.get("is_organization") if isinstance(c, dict) else c.is_organization)]
    others += [_line(c) for c in characters if isinstance(c, dict) and not c.get("is_organization")
               and not any(c is person for person in people)]
    try:
        reply = await ai_service.call_with_json_retry(
            prompt=_request(project, people, others), max_retries=2, auto_mcp=False, **options,
        )
    except Exception as e:
        logger.warning(f"⚠️ 补全角色信息失败，按原样保存: {e}")
        return
    answers = [item for item in (reply if isinstance(reply, list) else [reply]) if isinstance(item, dict)]
    by_name = {_text(item.get("name")).casefold(): item for item in answers}
    for person in people:
        name = _text(person.get("name")).casefold()
        answer = by_name.get(name) or (answers[0] if len(people) == len(answers) == 1 else {})
        details = {field: answer.get(field) for field in _missing(person)}
        _clean(details)
        person.update(details)
        if _missing(person):
            logger.warning(f"⚠️ 角色 {person.get('name')} 仍缺少: {_missing(person)}")
