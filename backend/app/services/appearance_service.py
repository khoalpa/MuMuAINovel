"""Writes a fuller description of how a character or an organization looks.

The model answers with one short sentence per feature, and the code joins them. Small models
asked for one paragraph skipped features and mixed up their order. The order matters: chapters
only read the beginning of a description, so the lasting features come first.
"""
import random
import re
from typing import Any, Iterable, Optional

from app.models.character import Character
from app.models.project import Project
from app.services.json_helper import as_text
from app.services.prompt_language import clip, language, localized, tr
from app.services.prompt_service import PromptService

_WORDS = re.compile(r"[\u3400-\u9fff]|[^\W\u3400-\u9fff]+")
_PARTS = re.compile(r"(?<!\d)[,.]|[,.](?!\d)|[;，。；、\n]")  # "1,75 m" is one part
_END = (".", "!", "?", "…", "。", "！", "？")
# Words that say nothing about the look itself ("always carries a brush" and "always carries a pencil").
_FILLERS = set("thường luôn hay mặc mang theo có và với always often usually wears wearing carries carrying has with and a an the of in".split())


def _marks() -> str:
    """Ideas for a recognizable mark. With a fixed list everyone got the first one, without a list a scar."""
    ideas = localized(
        "nốt ruồi, tàn nhang, răng khểnh, má lúm, kính đeo, lông mày rậm, vết bớt, bàn tay chai, khuyên tai, hình xăm nhỏ, tóc bạc sớm, cằm chẻ, tai vểnh",
        "a mole, freckles, a crooked tooth, dimples, glasses, thick eyebrows, a birthmark, calloused hands, an earring, a small tattoo, early grey hair, a cleft chin, protruding ears",
        "痣, 雀斑, 虎牙, 酒窝, 眼镜, 浓眉, 胎记, 长茧的手, 耳环, 小纹身, 少白头, 美人沟, 招风耳",
    ).split(", ")
    return tr("、").join(random.sample(ideas, 3))


def _parts(text: Optional[str]) -> list[str]:
    return [part.strip() for part in _PARTS.split(text or "") if part.strip()]


def _words(text: str) -> set[str]:
    words = set(_WORDS.findall(text.casefold()))
    return words - _FILLERS or words


def _sentences(parts: Iterable[str]) -> str:
    sentences = [part[:1].upper() + part[1:] + ("" if part.endswith(_END) else tr("。")) for part in parts]
    return ("" if language.get() == "zh-CN" else " ").join(sentences)


def join_features(reply: dict, before: Optional[str]) -> str:
    """One text from the answer. Details of the earlier text that the model left out go in front."""
    features = [(as_text(value) or "").strip() for value in reply.values()]
    features = [feature for feature in features if feature.strip("….")]
    described = [_words(feature) for feature in features]
    # The model may reword a detail a little: it counts as kept with three quarters of its words in one feature.
    lost = [
        part for part in _parts(before)
        if not any(len(_words(part) & words) * 4 >= len(_words(part)) * 3 for words in described)
    ]
    return _sentences(lost + features) if features else ""


async def build_prompt(
    project: Project, subject: Any, others: Iterable[Character], user_id: str = None, db: Any = None
) -> str:
    """subject: the fields of the form, which may differ from what is saved."""
    def line(label: str, value: Optional[str], limit: int = 50) -> str:
        return tr(label, clip(" ".join((value or "").split()), limit)).strip() if (value or "").strip() else ""

    if subject.is_organization:
        key = "ORGANIZATION_APPEARANCE"
        details = [
            line("- 名称: {0}", subject.name).lstrip("- "),
            line("  组织类型: {0}", subject.organization_type),
            line("  组织目的: {0}", subject.organization_purpose),
            line("  所在地: {0}", subject.location),
            line("  代表颜色: {0}", subject.color),
        ]
    else:
        key = "CHARACTER_APPEARANCE"
        details = [
            line("- 名称: {0}", subject.name).lstrip("- "),
            line("  年龄: {0}", subject.age),
            line("  性别: {0}", "" if subject.gender == "其他" else tr(subject.gender or "")),
            line("  职业: {0}", subject.career),
            line("  性格: {0}", subject.personality),
        ]
    details.append(line("  背景: {0}", subject.background, 100))
    template = await PromptService.get_template_with_fallback(key, user_id=user_id, db=db)
    nothing = tr("未设定")
    return PromptService.format_prompt(
        template,
        title=project.title,
        genre=project.genre or nothing,
        time_period=clip(project.world_time_period, 60) or nothing,
        location=clip(project.world_location, 60) or nothing,
        details="\n".join(filter(None, details)) or nothing,
        appearance="\n".join(f"- {part}" for part in _parts(subject.appearance)) or nothing,
        others="\n".join(f"- {other.name}: {clip(other.appearance, 50)}" for other in others) or nothing,
        marks=_marks(),
    )


async def write_appearance(ai_service: Any, prompt: str, before: Optional[str]) -> str:
    reply = await ai_service.call_with_json_retry(
        prompt=prompt, max_retries=2, expected_type="object", auto_mcp=False)
    text = join_features(reply, before)
    if not text:
        raise ValueError("AI没有返回外貌描写，请重试")
    return text
