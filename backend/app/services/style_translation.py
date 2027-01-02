"""Translates Chinese writing styles into the language of the interface.

qwen3:8b copied the Chinese text when it was asked to translate it as a whole, and did not when
every line had its own JSON field. So the unit of work is a line, and a few lines go out together.

A list of forbidden words is not translated. It names worn phrases of Chinese fiction, which never
occur in a Vietnamese or English chapter, and a small model got many of the single words wrong.
Worn phrases of the target language take its place.
"""
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.logger import get_logger
from app.services.json_helper import as_text
from app.services.prompt_language import _resources, language, localized
from app.services.token_limit import TruncatedReply

logger = get_logger(__name__)

_HAN = re.compile("[\u3400-\u9fff]")
# A bullet and a number stay in front of the translated line. Left in the line, the number misled the model.
_MARKER = re.compile(r"(\s*)(?:([-•·]|[*#]{1,6}(?=\s))\s*)?(?:[（(]?(?:(\d{1,2})[.．、)）](?!\d)|([一二三四五六七八九十]{1,3})[、)）])\s*)?")
_DIGITS = "一二三四五六七八九"
_SENTENCES = re.compile(r"[^。！？；!?;]*[。！？；!?;]*")
_FORBID = re.compile("禁|避免|不要|不用|不得|不能|别用|勿|杜绝|少用|慎用")
_WORDS = re.compile("词|用语|短语|表达|表述|句式|说法|字眼")
_SEPARATORS = re.compile(r"[、，,；;/|\s“”\"「」『』]+")
_AI = re.compile("(?<![A-Za-z])[Aa][Ii](?![A-Za-z])")
_JSON_KEY = re.compile(r'"[A-Za-z_][A-Za-z0-9_.-]*"\s*:')
_QUOTED = re.compile(r'("(?:[^"\\]|\\.)*")')
_IMPORTED = re.compile(r"从提示词工坊导入\s*[:：]?\s*")

MIN_LIST = 12        # entries that make a line a list of words
MAX_PIECE = 300      # characters of one JSON field
MAX_BATCH = 500      # characters of one request
MAX_LINES = 20       # fields of one request
RETRIES = 2          # for the lines that are missing or still contain Chinese


@dataclass
class Piece:
    """One JSON field: a line, or some sentences of a long line."""
    source: str
    result: str = ""
    quoted: bool = False  # a string of JSON

    @property
    def left(self) -> int:
        return len(_HAN.findall(self.result)) if self.result else len(_HAN.findall(self.source)) + 1


@dataclass
class Text:
    """A text as literal parts and pieces to translate, in their order."""
    parts: list = field(default_factory=list)
    list_replaced: bool = False


def _number(text: str) -> int:
    """Chinese numerals up to 99."""
    tens, ten, ones = text.rpartition("十")
    return ((_DIGITS.find(tens) + 1 if tens else 1) * 10 if ten else 0) + (_DIGITS.find(ones) + 1 if ones else 0)


def _term(text: str) -> str | None:
    entry = _resources("style-translation.json")["terms"].get(_AI.sub("AI", text.strip()))
    return entry[language.get()] if entry else None


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _glossary(text: str) -> str:
    """The terms that occur in a text. A term inside a longer one does not count."""
    terms = _resources("style-translation.json")["terms"]
    found = []
    for term in sorted(terms, key=len, reverse=True):
        if term in text:
            text = text.replace(term, "\n")
            found.append(f"{term} = {terms[term][language.get()]}")
    return "; ".join(found)


def _pieces(line: str) -> list[Piece]:
    pieces = [""]
    for sentence in _SENTENCES.findall(line):
        if pieces[-1] and len(pieces[-1]) + len(sentence) > MAX_PIECE:
            pieces.append("")
        pieces[-1] += sentence
    return [Piece(piece.strip()) for piece in pieces if piece.strip()]


def _forbidden_words(line: str, heading: str) -> str | None:
    """What stands in front of the words when a line lists forbidden words, otherwise None."""
    head, colon, words = re.split("([:：])", line, maxsplit=1) if re.search("[:：]", line) else ("", "", line)
    title = head or heading
    if not (_FORBID.search(title) and _WORDS.search(title)):
        return None
    entries = [entry for entry in _SEPARATORS.split(words.strip("。. ")) if entry]
    if len(entries) < MIN_LIST or sum(map(len, entries)) > 8 * len(entries):
        return None
    return head


def _json_parts(line: str) -> list:
    """A line of JSON keeps everything but the Chinese in its strings."""
    parts = []
    for part in _QUOTED.split(line):
        if not _HAN.search(part):
            parts.append(part)
        elif part.startswith('"'):
            parts += ['"', Piece(part[1:-1], quoted=True), '"']
        else:
            start = _HAN.search(part).start()  # a comment
            parts += [part[:start], Piece(part[start:].strip())]
    return parts


def _plan(source: str) -> Text:
    text = Text()
    term = _term(source)
    if term:
        text.parts.append(_capital(term))
        return text
    imported = _IMPORTED.match(source)
    if imported:
        text.parts.append(_capital(_term("从提示词工坊导入")))
        source = source[imported.end():]
        if source.strip():
            text.parts.append(": ")
    heading = ""
    for number, line in enumerate(source.splitlines()):
        if number:
            text.parts.append("\n")
        if not _HAN.search(line):
            text.parts.append(line)
            continue
        if _JSON_KEY.search(line):
            text.parts += _json_parts(line)
            continue
        marker = _MARKER.match(line)
        number = marker[3] or (_number(marker[4]) if marker[4] else "")
        text.parts.append(marker[1] + (f"{marker[2]} " if marker[2] else "") + (f"{number}. " if number else ""))
        body = line[marker.end():].strip()
        head = _forbidden_words(body, heading)
        if head is None:
            for index, piece in enumerate(_pieces(body)):
                text.parts += [" ", piece] if index else [piece]
        else:
            if head:
                text.parts += [Piece(head), ": "]
            text.parts.append(
                localized("như danh sách ở trên.", "as listed above.", "") if text.list_replaced
                else "; ".join(_resources("style-translation.json")["cliches"][language.get()]) + "."
            )
            text.list_replaced = True
        heading = body
    return text


class StyleTranslation:
    """Usage: run translate() on each of the batches, then read the results."""

    def __init__(self, ai_service: Any, sources: Iterable[str]):
        self.ai_service = ai_service
        self.sources = list(sources)
        translated = language.get() != "zh-CN"
        self.texts = [
            _plan(source) if translated and _HAN.search(source) else Text([source]) for source in self.sources
        ]
        self.answered = False
        self.batches: list[list[Piece]] = []
        size = 0
        for piece in (part for text in self.texts for part in text.parts if isinstance(part, Piece)):
            if not self.batches or size + len(piece.source) > MAX_BATCH or len(self.batches[-1]) == MAX_LINES:
                self.batches.append([])
                size = 0
            self.batches[-1].append(piece)
            size += len(piece.source)

    async def translate(self, batch: list[Piece]) -> None:
        """Lines without a usable answer keep their original text, so that a long text is not lost for one of them."""
        try:
            await self._ask(batch)
        except ValueError as exc:
            if isinstance(exc, TruncatedReply) and len(batch) > 1:
                middle = len(batch) // 2
                await self.translate(batch[:middle])
                await self.translate(batch[middle:])
                return
            # The first answer of all shows whether the model can do this at the current settings.
            if not self.answered:
                raise
            logger.warning("No translation for %s lines: %s", len(batch), exc)
            return
        for _ in range(RETRIES):
            again = [piece for piece in batch if piece.left]
            if not again:
                break
            try:
                await self._ask(again, temperature=0.7)
            except ValueError as exc:
                logger.warning("No better translation for %s lines: %s", len(again), exc)
        for piece in batch:
            # Mostly Chinese: the original is more use than a mixture.
            if piece.left * 3 > len(_HAN.findall(piece.source)):
                piece.result = ""

    async def _ask(self, pieces: list[Piece], temperature: float = 0.2) -> None:
        key = localized("vi", "en", "zh")
        # The terms spell it "AI味", many authors "Ai味".
        lines = _AI.sub("AI", "\n".join(f"{key}_{number}: {piece.source}" for number, piece in enumerate(pieces, 1)))
        answer = "{" + ", ".join(f'"{key}_{number}": "…"' for number in range(1, len(pieces) + 1)) + "}"
        terms = _glossary(lines)
        reply = await self.ai_service.call_with_json_retry(
            system_prompt=localized(
                "You are a Chinese-to-Vietnamese translator. Every value you write is natural Vietnamese, never Chinese.",
                "You are a Chinese-to-English translator. Every value you write is natural English, never Chinese.", ""),
            prompt=f"{lines}\n\n" + (localized("Thuật ngữ: ", "Terms: ", "") + terms + ".\n\n" if terms else "") + localized(
                "Các dòng trên là tên, mô tả và yêu cầu của những phong cách viết truyện. Dịch từng dòng sang tiếng Việt tự nhiên, "
                "dùng đúng thuật ngữ đã cho. Dịch đủ ý, giữ nguyên ý cấm hay cho phép, không thêm, không giải thích, không để lại chữ Hán.\n"
                f"Trả về JSON, khóa {key}_1 là bản dịch của đúng dòng {key}_1, cứ thế tiếp tục:\n",
                "The lines above are names, descriptions and rules of writing styles for fiction. Translate each line into natural English "
                "and use the given terms. Keep the full meaning and what is forbidden or allowed, add nothing, explain nothing, leave no Chinese characters.\n"
                f"Return JSON where {key}_1 is the translation of exactly the line {key}_1, and so on:\n", "") + answer,
            temperature=temperature, max_retries=2, expected_type="object", auto_mcp=False, think=False,
        )
        self.answered = True
        for number, piece in enumerate(pieces, 1):
            result = re.sub(r"\s*\n\s*", " ", (as_text(reply.get(f"{key}_{number}")) or "").strip())
            result = re.sub(rf"^{key}_\d+:\s*", "", result)
            if not result.strip("….") or (piece.result and len(_HAN.findall(result)) >= piece.left):
                continue
            # For a short label such as "改写前：" the model may repeat its instructions or the next line.
            if len(result) > 6 * len(piece.source) + 40:
                continue
            if piece.quoted:
                result = result.replace("\\", "").replace('"', "'")
            # A name has no full stop, and a small model likes to add one.
            if result.endswith(".") and not re.search(r"[。.！!？?；;…]$", piece.source):
                result = result.rstrip(".")
            piece.result = _capital(result)

    def results(self) -> list[dict]:
        """text: the translation. untranslated: lines that still contain Chinese."""
        return [{
            "text": "".join(part if isinstance(part, str) else part.result or part.source for part in text.parts).strip(),
            "untranslated": sum(1 for part in text.parts if isinstance(part, Piece) and part.left),
            "list_replaced": text.list_replaced,
        } for text in self.texts]
