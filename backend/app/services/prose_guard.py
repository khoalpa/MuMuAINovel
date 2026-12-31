"""Stop a model that starts copying its own chapter."""
import re
from contextlib import aclosing
from typing import Any, AsyncGenerator

from app.logger import get_logger

logger = get_logger(__name__)

LOOP_WORDS = 60


async def stop_loops(stream: AsyncGenerator[Any, None]) -> AsyncGenerator[Any, None]:
    """Pass prose through and end it once the model repeats itself word for word.

    Small models can write one scene again and again until max_tokens. Text that matches
    an earlier line is held back until it differs. After LOOP_WORDS copied words in a row
    the held text is dropped and the request is closed.
    """
    seen: set[str] = set()
    line = ""       # current line so far
    held = ""       # text that so far only repeats earlier lines
    copied = 0      # words in the complete lines of held
    is_new = False  # the current line already differs from every earlier line
    async with aclosing(stream):
        async for chunk in stream:
            if not isinstance(chunk, str):
                yield chunk
                continue
            for piece in re.split(r"(\n)", chunk):
                if piece == "\n":
                    text = line.strip()
                    if is_new or (text and text not in seen):
                        seen.add(text)
                        yield held + piece
                        held, copied = "", 0
                    elif held:
                        copied += len(text.split())
                        held += piece
                    else:
                        yield piece
                    line, is_new = "", False
                elif piece:
                    line += piece
                    text = line.strip()  # models often end lines with two spaces
                    if not is_new and any(old.startswith(text) for old in seen):
                        held += piece
                        if copied + len(text.split()) >= LOOP_WORDS:
                            logger.warning(f"⚠️ 模型开始逐字重复已写内容，提前结束生成（重复 {LOOP_WORDS} 词以上）")
                            return
                    else:
                        is_new = True
                        yield held + piece
                        held, copied = "", 0
    if held:
        yield held
