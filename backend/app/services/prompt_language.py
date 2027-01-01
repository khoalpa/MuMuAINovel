"""Per-request language for built-in prompts and generated prose."""
import hashlib
import json
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

from starlette.requests import Request

language = ContextVar("prompt_language", default="zh-CN")
_HAN = re.compile("[\u4e00-\u9fff]")
LOCALES = {"vi": "vi-VN", "en": "en-US", "zh": "zh-CN"}


class PromptLanguageMiddleware:
    """Keep the locale active through the last SSE chunk, without global mutation."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        requested = (request.headers.get("x-ui-language")
                     or request.query_params.get("ui_language")
                     or request.headers.get("accept-language", "zh"))
        code = requested.split(",")[0].split(";")[0].strip().lower().split("-")[0]
        token = language.set(LOCALES.get(code, "zh-CN"))
        try:
            await self.app(scope, receive, send)
        finally:
            language.reset(token)


@lru_cache(maxsize=2)
def catalog(locale: str) -> dict[str, str]:
    if locale not in ("vi-VN", "en-US"):
        return {}
    path = Path(__file__).with_name("prompts") / f"{locale}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def localized(vi: str, en: str, zh: str) -> str:
    return {"vi-VN": vi, "en-US": en}.get(language.get(), zh)


def tr(source: str, *values) -> str:
    """Localize a label or instruction that code assembles into a prompt.

    The Chinese source is the lookup key, so the zh-CN output never changes and
    text without a translation (user data) passes through untouched.
    """
    entry = _resources("context.json").get(source) if language.get() != "zh-CN" else None
    text = entry[language.get()] if entry else source
    return text.format(*values) if values else text


def label_in(locale: str, source: str) -> str:
    """A built-in label, such as a stored relation name, in a language other than that of the request."""
    entry = _resources("context.json").get(source)
    return entry[locale] if entry else source


def premise(description: str | None) -> str:
    """The story blurb for vi/en prompts whose templates have no field for it.

    Without it the cast and outline steps rename the people the blurb already introduced.
    """
    description = (description or "").strip()
    if not description:
        return ""
    label = localized(
        "Giới thiệu truyện (giữ đúng tên, nghề, nơi chốn và mốc thời gian đã nêu; nếu Yêu cầu nói khác thì theo Yêu cầu): ",
        "Story blurb (keep the names, jobs, places and dates it gives; where the requirements differ, follow the requirements): ",
        "",
    )
    return f"{label}{description}\n" if label else ""


def clip(text: str | None, limit: int, suffix: str = "") -> str:
    """Shorten context to a budget expressed in Chinese characters.

    Vietnamese and English need roughly three times as many characters for the
    same content, and must not be cut in the middle of a word.
    """
    text = text or ""
    if language.get() == "zh-CN":
        return text[:limit] + (suffix if len(text) > limit else "")
    limit *= 3
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(None, 1)[0] + "…"


def text_length(text: str | None) -> int:
    """Length in the unit prompts use: characters for Chinese, words otherwise."""
    text = text or ""
    return len(text) if language.get() == "zh-CN" else len(text.split())


_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff]")


def count_words(text: str | None) -> int:
    """Length shown to the user and stored with a chapter, in the unit of the text itself.

    Chinese keeps its character count, everything else counts words. The unit follows the
    text and not the interface language, because the stored number outlives the request.
    countWords() in frontend/src/i18n/runtime.ts must stay the same.
    """
    text = text or ""
    words = len(text.split())
    return len(text) if len(_CJK.findall(text)) >= max(words, 1) else words


def with_language(system_prompt: str | None, prose: bool = False) -> str | None:
    """Apply also to custom prompts, direct calls, tools and skill workflows.

    Prose requests must not mention JSON, keys or IDs: small models then wrapped the
    chapter in an object with fields named after those very words.
    """
    instruction = localized(
        "Viết hoàn toàn bằng tiếng Việt tự nhiên, kể cả lời thoại, dù tư liệu dùng ngôn ngữ khác. "
        "Không chen chữ Hán hay từ ngữ của ngôn ngữ khác vào câu văn. Giữ nguyên tên riêng. "
        "Trả lời thẳng bằng văn bản thông thường.",
        "Write in natural English throughout, dialogue included, even when source material uses another language. "
        "Never mix Chinese characters or other languages into the text. Preserve proper names. "
        "Answer directly in ordinary text.",
        "",
    ) if prose else ""
    instruction = instruction or localized(
        "Viết toàn bộ nội dung cho người đọc bằng tiếng Việt tự nhiên, kể cả tiêu đề, "
        "lời thoại, gợi ý và giá trị văn bản trong JSON, dù tư liệu dùng ngôn ngữ khác. "
        "Không chen chữ Hán hay từ ngữ của ngôn ngữ khác vào câu văn. "
        "Chỉ trả JSON khi yêu cầu nêu rõ, và khi đó giữ nguyên khóa JSON, mã quy ước và ID. "
        "Giữ nguyên tên riêng và trích dẫn nguyên văn.",
        "Write all reader-facing content in natural English, including titles, dialogue, "
        "suggestions and JSON text values, even when source material uses another language. "
        "Never mix Chinese characters or other languages into the prose. "
        "Return JSON only when the request explicitly asks for it, and then preserve JSON keys, enum codes and IDs. "
        "Preserve proper names and verbatim quotes.",
        "请用简体中文撰写所有面向读者的内容。保留输出格式、JSON键名、枚举值、ID、专有名称和原文引用。",
    )
    return f"{system_prompt}\n\n{instruction}" if system_prompt else instruction

def fill_example(prompt: str, values: dict) -> str:
    """Give the one-item list at the end of a vi/en prompt as many items as requested.

    Small models trust the example over the instruction and sometimes return one item.
    """
    count = values.get("target_chapter_count") or values.get("chapter_count")
    start = values.get("start_index") or values.get("start_chapter") or 1
    head, bracket, tail = prompt.rpartition("\n[\n")
    if language.get() == "zh-CN" or not bracket or not isinstance(count, int) or count < 2:
        return prompt
    try:
        items = json.loads(bracket + tail)
    except ValueError:
        return prompt
    key = next((k for k in ("sub_index", "chapter_number") if isinstance(items[0], dict) and k in items[0]), None)
    if len(items) != 1 or not key:
        return prompt
    items = [{**items[0], key: start + i} for i in range(min(count, 5))]
    return f"{head}\n{json.dumps(items, ensure_ascii=False, indent=2)}"


@lru_cache(maxsize=4)
def _resources(name: str) -> dict:
    return json.loads((Path(__file__).with_name("prompts") / name).read_text(encoding="utf-8"))


def style_text(style) -> str:
    source = style.prompt_content or ""
    locale = language.get()
    if locale == "zh-CN" or style.style_type != "preset":
        return source
    return _resources(f"styles-{locale}.json").get(" ".join(source.split()), source)


def style_instruction(content: str) -> str:
    return localized(
        "Duy trì nhất quán phong cách sau trong toàn bộ chương:",
        "Maintain the following writing style throughout the chapter:",
        "请在整章中严格遵循以下写作风格要求：",
    ) + "\n\n" + content


def localized_skill(skill: dict) -> dict:
    """Localize only unmodified built-in workflows. Never mutate the shared cache."""
    locale = language.get()
    if locale == "zh-CN":
        return skill
    entry = _resources("skills.json").get(skill.get("name"))
    if not entry:
        return skill
    body = skill["content"].partition("\n\n---\n\n## 附录：参考资料知识库\n")[0]
    if hashlib.sha256(body.encode()).hexdigest() != entry["source_sha256"]:
        return skill
    workflow = entry[locale]
    content = workflow
    # The built-in references are Chinese and web-novel specific. For story-long-write they add
    # over 200,000 characters, which pushes the workflow itself out of the context window.
    references = {
        name: text for name, text in (skill.get("references") or {}).items()
        if len(_HAN.findall(text)) * 5 < len(text)
    }
    if references:
        heading = localized("Tư liệu tham khảo tùy chọn", "Optional reference material", "")
        content += f"\n\n---\n\n## {heading}\n"
        content += "\n".join(f"### {name}\n{text}" for name, text in references.items())
    return {**skill, "content": content, "workflow": workflow}
