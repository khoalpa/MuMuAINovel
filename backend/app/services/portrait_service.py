"""Pictures of characters and organizations, drawn with the model that is set up for covers."""
from __future__ import annotations

import asyncio
import base64
import os
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable, Optional

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import PROJECT_ROOT
from app.database import get_engine
from app.logger import get_logger
from app.models.character import Character
from app.models.project import Project
from app.services.background_task_service import TaskProgressTracker
from app.services.cover_generation_service import cover_generation_service
from app.services.prompt_language import tr
from app.services.prompt_service import PromptService

logger = get_logger(__name__)

TASK_TYPE = "portrait_generate"
SIZE = 1024
STORAGE_DIR = PROJECT_ROOT / "storage" / "generated_portraits"
# The service refuses every request, so the rest of a batch would fail as well.
STOPPING = {401, 402, 403, 429, 503}
REFERENCE_SIZE = 512  # enough for a face; larger ones only take longer
# Without "手绘" (drawn by hand): a small model then adds a drawing hand to the picture.
STYLES = {
    "default": "半写实小说插画，笔触柔和，光线柔和",
    "anime": "日本动漫插画，线条清晰，平涂上色，色彩明快",
    "comic": "彩色漫画，轮廓线粗重，阴影强烈，色彩鲜艳",
    "watercolor": "水彩画，颜色在白纸上轻轻晕染，线条纤细",
    "ink": "水墨画，墨色在宣纸上晕开，用色极少，大量留白",
    "oil": "古典油画，笔触厚重，明暗对比强烈，色调温暖深沉",
    "photo": "写实电影剧照，自然光，浅景深",
}


def picture_path(character_id: str) -> Path:
    return STORAGE_DIR / f"{character_id}.jpg"


def picture_style(project: Project) -> str:
    return project.picture_style or tr(STYLES["default"])


def _jpeg(source: bytes | Path, size: int) -> bytes:
    with Image.open(BytesIO(source) if isinstance(source, bytes) else source, formats=("PNG", "JPEG", "WEBP")) as image:
        picture = ImageOps.exif_transpose(image).convert("RGB")  # phones store photos lying on their side
    picture.thumbnail((size, size))
    buffer = BytesIO()
    picture.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def store_jpeg(path: Path, content: bytes, size: int) -> None:
    data = _jpeg(content, size)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_bytes(data)
    os.replace(partial, path)


def is_ours(character: Character) -> bool:
    return (character.avatar_url or "").startswith(f"/api/characters/{character.id}/")


def reference_picture(character: Character) -> Optional[bytes]:
    """The picture for an image model to look at. Pictures at other addresses are not fetched."""
    path = picture_path(character.id)
    return _jpeg(path, REFERENCE_SIZE) if is_ours(character) and path.is_file() else None


def save_picture(character_id: str, content: bytes) -> str:
    """Store a picture as JPEG, whatever its format was, and return its address.

    The address asks for a login and changes with every picture, so that browsers do not show an old one.
    """
    store_jpeg(picture_path(character_id), content, SIZE)
    return f"/api/characters/{character_id}/portrait?v={time.time_ns() // 1_000_000}"


def delete_pictures(character_ids: Iterable[str]) -> None:
    for character_id in character_ids:
        picture_path(character_id).unlink(missing_ok=True)


def export_picture(character: Character) -> dict[str, Any]:
    """Fields for an export file. Our address works only in this installation, so the picture itself goes along."""
    path = picture_path(character.id)
    if not is_ours(character):
        return {"avatar_url": character.avatar_url}
    return {
        "avatar_image": base64.b64encode(path.read_bytes()).decode() if path.is_file() else None,
        "avatar_uploaded": character.avatar_uploaded,
    }


def import_picture(character: Character, data: dict) -> bool:
    """Counterpart of export_picture(). The character needs its ID. False: the file holds a broken picture."""
    character.avatar_url = data.get("avatar_url")
    if data.get("avatar_image"):
        try:
            character.avatar_url = save_picture(character.id, base64.b64decode(data["avatar_image"]))
            character.avatar_uploaded = bool(data.get("avatar_uploaded"))
        except Exception as exc:
            logger.warning("Unreadable picture in an import file: character=%s error=%s", character.id, exc)
            return False
    return True


async def default_prompt(character: Character, project: Project, user_id: str, db: AsyncSession) -> str:
    try:
        return await PromptService.build_portrait_prompt(
            character, style=picture_style(project), genre=project.genre, user_id=user_id, db=db)
    except (ValueError, IndexError) as exc:
        # Only a template edited by the user can be malformed.
        raise HTTPException(status_code=400, detail=f"提示词模板格式错误：{exc}") from exc


def error_reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return cover_generation_service._extract_upstream_error_detail(exc)
    if isinstance(exc, HTTPException):
        return str(exc.detail)
    return str(exc) or type(exc).__name__  # a timeout has no text


def _is_stopping(exc: Exception) -> bool:
    status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else getattr(exc, "status_code", None)
    return isinstance(exc, httpx.TransportError) or status in STOPPING


async def _draw(
    sessions: async_sessionmaker,
    tracker: TaskProgressTracker,
    character_id: str,
    index: int,
    total: int,
    prompt: Optional[str],
    missing_only: bool,
    keep_uploads: bool,
) -> bool:
    """Draw one picture. No database connection is held while the model works, which can take minutes."""
    user_id = tracker.user_id
    async with sessions() as db:
        character = await db.get(Character, character_id)
        if not character or (missing_only and character.avatar_url) or (keep_uploads and character.avatar_uploaded):
            return False
        before = character.avatar_url
        await tracker.generating(index, total, f"正在绘制第 {index + 1}/{total} 张图像：{character.name}")
        provider, model = await cover_generation_service.image_model(db=db, user_id=user_id)
        default = await default_prompt(character, await db.get(Project, character.project_id), user_id, db)
        prompt = (prompt or character.avatar_prompt or default).strip()

    result = await provider.generate_cover(prompt=prompt, model=model, width=SIZE, height=SIZE)
    if await tracker.check_cancelled():
        return False

    async with sessions() as db:
        character = await db.get(Character, character_id)
        if not character:  # deleted in the meantime
            return False
        if character.avatar_uploaded and character.avatar_url != before:  # uploaded in the meantime
            return False
        character.avatar_url = await asyncio.to_thread(save_picture, character_id, result["content"])
        # An unchanged prompt is not stored, so that it keeps following the description of the character.
        character.avatar_prompt = None if prompt == default.strip() else prompt
        character.avatar_uploaded = False
        await db.commit()
    return True


async def draw_pictures(
    task_id: str,
    user_id: str,
    character_ids: list[str],
    prompt: Optional[str] = None,
    missing_only: bool = False,
    keep_uploads: bool = False,
) -> None:
    """Background task: draw the pictures one after the other."""
    sessions = async_sessionmaker(await get_engine(user_id), class_=AsyncSession, expire_on_commit=False)
    tracker = TaskProgressTracker(task_id, user_id, "角色图像")
    await tracker.start()
    total, drawn, failures = len(character_ids), 0, []
    for index, character_id in enumerate(character_ids):
        if await tracker.check_cancelled():
            return
        try:
            drawn += await _draw(sessions, tracker, character_id, index, total, prompt, missing_only, keep_uploads)
        except Exception as exc:
            logger.error("Picture failed: character=%s error=%s", character_id, exc, exc_info=True)
            failures.append(error_reason(exc))
            if _is_stopping(exc):
                break

    await tracker.set_result({"drawn": drawn, "failed": len(failures)})
    if failures and not drawn:
        await tracker.error(failures[0])
    elif failures:
        await tracker.complete(f"已绘制 {drawn} 张图像，{len(failures)} 张失败（{failures[0]}）")
    else:
        await tracker.complete(f"已绘制 {drawn} 张图像")
