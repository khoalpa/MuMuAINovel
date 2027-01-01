"""Pictures of scenes from the story, in which the characters keep the face of their own picture."""
from __future__ import annotations

import asyncio
import base64
import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import PROJECT_ROOT
from app.database import get_engine
from app.logger import get_logger
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.outline import Outline
from app.models.project import Project
from app.models.scene_picture import ScenePicture
from app.services.background_task_service import TaskProgressTracker
from app.services.cover_generation_service import cover_generation_service
from app.services.portrait_service import error_reason, picture_style, reference_picture, store_jpeg
from app.services.prompt_service import PromptService

logger = get_logger(__name__)

TASK_TYPE = "scene_generate"
WIDTH, HEIGHT = 1248, 832  # 3:2, which every provider offers
MAX_CHARACTERS = 4  # each one is a picture for the model to look at, which takes time and memory
STORAGE_DIR = PROJECT_ROOT / "storage" / "generated_scenes"


def picture_path(project_id: str, picture_id: str) -> Path:
    return STORAGE_DIR / project_id / f"{picture_id}.jpg"


def delete_project_pictures(project_id: str) -> None:
    shutil.rmtree(STORAGE_DIR / project_id, ignore_errors=True)


def character_ids(picture: ScenePicture) -> list[str]:
    return json.loads(picture.character_ids or "[]")


def _json(value: Any) -> dict:
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        data = None
    return data if isinstance(data, dict) else {}


async def planned_scenes(chapter: Chapter, db: AsyncSession) -> list[str]:
    """The scenes that the chapter plan or the outline already lists, as text."""
    outline_filter = (
        Outline.id == chapter.outline_id if chapter.outline_id
        else (Outline.project_id == chapter.project_id) & (Outline.order_index == chapter.chapter_number)
    )
    outline = (await db.execute(select(Outline).where(outline_filter).limit(1))).scalar_one_or_none()
    scenes = _json(chapter.expansion_plan).get("scenes") or _json(outline.structure if outline else None).get("scenes")
    texts = []
    for scene in scenes if isinstance(scenes, list) else []:
        if isinstance(scene, dict):
            people = scene.get("characters")
            people = ", ".join(map(str, people)) if isinstance(people, list) else people
            scene = ". ".join(str(part).strip(" .") for part in (scene.get("location"), people, scene.get("purpose")) if part)
        if str(scene or "").strip():
            texts.append(str(scene).strip())
    return texts


async def _characters(ids: Iterable[str], project_id: str, db: AsyncSession) -> list[Character]:
    """People first: the place they are in is the last picture the prompt names."""
    result = await db.execute(select(Character).where(Character.project_id == project_id, Character.id.in_(list(ids))))
    return sorted(result.scalars(), key=lambda character: (bool(character.is_organization), character.name, character.id))


async def draw_scene(
    task_id: str,
    user_id: str,
    project_id: str,
    chapter_id: Optional[str],
    characters: list[str],
    description: str,
) -> None:
    """Background task: draw one scene. No database connection is held while the model works."""
    sessions = async_sessionmaker(await get_engine(user_id), class_=AsyncSession, expire_on_commit=False)
    tracker = TaskProgressTracker(task_id, user_id, "场景图像")
    await tracker.start()
    try:
        async with sessions() as db:
            project = await db.get(Project, project_id)
            people = await _characters(characters, project_id, db)
            pictures = {person.id: await asyncio.to_thread(reference_picture, person) for person in people}
            provider, model = await cover_generation_service.image_model(db=db, user_id=user_id)
            prompt = await PromptService.build_scene_prompt(
                description,
                shown=[person for person in people if pictures[person.id]],
                described=[person for person in people if not pictures[person.id]],
                style=picture_style(project),
                user_id=user_id,
                db=db,
            )
        await tracker.generating(0, 1, "正在绘制场景图像")
        result = await provider.generate_cover(
            prompt=prompt, model=model, width=WIDTH, height=HEIGHT,
            references=[pictures[person.id] for person in people if pictures[person.id]],
        )
        if await tracker.check_cancelled():
            return
        async with sessions() as db:
            if not await db.get(Project, project_id):  # deleted in the meantime
                return
            if chapter_id and not await db.get(Chapter, chapter_id):
                chapter_id = None
            await add_picture(db, project_id, chapter_id, [person.id for person in people], description, result["content"])
            await db.commit()
    except Exception as exc:
        logger.error("Scene picture failed: project=%s error=%s", project_id, exc, exc_info=True)
        await tracker.error(error_reason(exc))
    else:
        await tracker.complete("场景图像已绘制")


async def add_picture(
    db: AsyncSession, project_id: str, chapter_id: Optional[str], ids: list[str], description: str, content: bytes
) -> None:
    picture = ScenePicture(
        id=str(uuid.uuid4()),
        project_id=project_id,
        chapter_id=chapter_id,
        character_ids=json.dumps(ids),
        description=description,
    )
    await asyncio.to_thread(store_jpeg, picture_path(project_id, picture.id), content, WIDTH)
    db.add(picture)


async def export_scene_pictures(project_id: str, db: AsyncSession) -> list[dict]:
    """For an export file. IDs differ after an import, so chapters and characters go by number and name."""
    numbers = dict((await db.execute(
        select(Chapter.id, Chapter.chapter_number).where(Chapter.project_id == project_id))).all())
    names = dict((await db.execute(select(Character.id, Character.name).where(Character.project_id == project_id))).all())
    result = await db.execute(
        select(ScenePicture).where(ScenePicture.project_id == project_id).order_by(ScenePicture.created_at, ScenePicture.id))
    items = []
    for picture in result.scalars():
        path = picture_path(project_id, picture.id)
        if path.is_file():
            items.append({
                "chapter_number": numbers.get(picture.chapter_id),
                "characters": [names[key] for key in character_ids(picture) if key in names],
                "description": picture.description,
                "image": base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode(),
            })
    return items


async def import_scene_pictures(project_id: str, items: list[dict], names: dict[str, str], db: AsyncSession) -> int:
    """Counterpart of export_scene_pictures(). Returns how many pictures could not be read."""
    numbers = dict((await db.execute(
        select(Chapter.chapter_number, Chapter.id).where(Chapter.project_id == project_id))).all())
    unreadable = 0
    for item in items:
        try:
            await add_picture(
                db, project_id, numbers.get(item.get("chapter_number")),
                [names[name] for name in item.get("characters") or [] if name in names],
                str(item.get("description") or ""), base64.b64decode(item["image"]),
            )
            # One at a time keeps the order, which the list shows by creation time.
            await db.flush()
        except Exception as exc:
            logger.warning("Unreadable scene picture in an import file: project=%s error=%s", project_id, exc)
            unreadable += 1
    return unreadable
