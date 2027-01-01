"""Sets the book title on a cover picture, for image models that cannot spell it."""
from __future__ import annotations

import re
import unicodedata
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# Playfair Display, SIL Open Font License (OFL.txt next to it).
FONT = Path(__file__).parents[1] / "assets" / "fonts" / "PlayfairDisplay.ttf"
BOLD = 700
# Latin with the Vietnamese letters, and typographic punctuation. test_local_cover.py checks the font has them.
DRAWABLE = re.compile("[\u0020-\u007e\u00a1-\u00ac\u00ae-\u00b4\u00b6-\u017e\u01a0\u01a1\u01af\u01b0\u1ea0-\u1ef9\u2013\u2014\u2018-\u201a\u201c-\u201e\u2026]+")
# Where the title may go, as parts of the picture. The bookshelf has a button above it and figures below.
TOP, WIDTH, HEIGHT = 0.09, 0.84, 0.32
LINE = 1.36  # leaves room for stacked accents such as Ố in a title in capitals


def _clean(title: str | None) -> str:
    return " ".join(unicodedata.normalize("NFC", title or "").split())


def can_draw_title(title: str | None) -> bool:
    return bool(DRAWABLE.fullmatch(_clean(title)))


def _font(size: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT), size)
    font.set_variation_by_axes([BOLD])
    return font


def _wrap(words: list[str], font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    lines = [words[0]]
    for word in words[1:]:
        longer = f"{lines[-1]} {word}"
        if font.getlength(longer) <= width:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def _fit(title: str, width: int, height: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    """The largest size at which the title fits, with lines of similar length."""
    words, room = title.split(), width * WIDTH
    for size in range(round(width * 0.15), round(width * 0.04), -2):
        font = _font(size)
        lines = _wrap(words, font, room)
        if max(map(font.getlength, lines)) <= room and len(lines) * size * LINE <= height * HEIGHT:
            break
    while len(lines) > 1:
        narrower = _wrap(words, font, max(map(font.getlength, lines)) - 1)
        if len(narrower) > len(lines) or max(map(font.getlength, narrower)) >= max(map(font.getlength, lines)):
            break
        lines = narrower
    return font, lines


def draw_title(content: bytes, title: str) -> bytes:
    """Returns the picture as JPEG with the title across its top."""
    image = Image.open(BytesIO(content)).convert("RGB")
    width, height = image.size
    font, lines = _fit(_clean(title), width, height)
    step = font.size * LINE
    top = height * TOP

    # Darken the top so that the light letters stay readable on any picture.
    shade = Image.linear_gradient("L").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    shade = shade.resize((width, min(height, round(top + step * len(lines) + height * 0.16))))
    image.paste((0, 0, 0), (0, 0), shade.point(lambda value: round(value * 0.75)))

    letters = Image.new("L", image.size)
    draw = ImageDraw.Draw(letters)
    for index, line in enumerate(lines):
        draw.text((width / 2, top + step * index), line, font=font, fill=255, anchor="ma")
    image.paste((0, 0, 0), (0, 0), letters.filter(ImageFilter.GaussianBlur(font.size * 0.08)))
    image.paste((255, 246, 228), (0, 0), letters)

    output = BytesIO()
    image.save(output, "JPEG", quality=92)
    return output.getvalue()
