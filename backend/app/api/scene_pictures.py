"""场景图像 API"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_user_id, verify_project_access
from app.database import get_db
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.scene_picture import ScenePicture
from app.services import scene_picture_service as service
from app.services.background_task_service import background_task_service
from app.services.cover_generation_service import cover_generation_service

router = APIRouter(prefix="/scene-pictures", tags=["场景图像"])


class ScenePictureItem(BaseModel):
    id: str
    chapter_id: Optional[str]
    character_ids: list[str]
    description: str
    url: str
    created_at: datetime


class ScenePictureRequest(BaseModel):
    project_id: str
    chapter_id: Optional[str] = None
    character_ids: list[str] = Field(default_factory=list, max_length=service.MAX_CHARACTERS)
    description: str = Field(..., min_length=1, max_length=2000, description="场景描述")


class ScenePictureTask(BaseModel):
    task_id: str


async def _picture(picture_id: str, request: Request, db: AsyncSession) -> ScenePicture:
    picture = await db.get(ScenePicture, picture_id)
    if not picture:
        raise HTTPException(status_code=404, detail="图像不存在，请重新绘制")
    await verify_project_access(picture.project_id, get_user_id(request), db)
    return picture


async def _chapter(chapter_id: str, request: Request, db: AsyncSession) -> Chapter:
    chapter = await db.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    await verify_project_access(chapter.project_id, get_user_id(request), db)
    return chapter


@router.get("", response_model=list[ScenePictureItem], summary="获取项目的场景图像")
async def list_scene_pictures(request: Request, project_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    await verify_project_access(project_id, get_user_id(request), db)
    result = await db.execute(
        select(ScenePicture).where(ScenePicture.project_id == project_id)
        .order_by(ScenePicture.created_at.desc(), ScenePicture.id)
    )
    return [
        ScenePictureItem(
            id=picture.id,
            chapter_id=picture.chapter_id,
            character_ids=service.character_ids(picture),
            description=picture.description,
            url=f"/api/scene-pictures/{picture.id}/image",
            created_at=picture.created_at,
        )
        for picture in result.scalars()
    ]


@router.get("/suggestions", response_model=list[str], summary="获取章节规划中的场景")
async def suggest_scenes(request: Request, chapter_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    return await service.planned_scenes(await _chapter(chapter_id, request, db), db)


@router.post("", response_model=ScenePictureTask, summary="绘制场景图像")
async def draw_scene_picture(payload: ScenePictureRequest, request: Request, db: AsyncSession = Depends(get_db)):
    user_id = get_user_id(request)
    await verify_project_access(payload.project_id, user_id, db)
    description = payload.description.strip()
    if not description:
        raise HTTPException(status_code=400, detail="请填写场景描述")
    ids = list(dict.fromkeys(payload.character_ids))
    known = await db.scalar(
        select(func.count()).select_from(Character)
        .where(Character.project_id == payload.project_id, Character.id.in_(ids)))
    if known != len(ids):
        raise HTTPException(status_code=404, detail="角色不存在")
    if payload.chapter_id and (await _chapter(payload.chapter_id, request, db)).project_id != payload.project_id:
        raise HTTPException(status_code=404, detail="章节不存在")
    # Wrong settings are reported now and not by a task that fails later.
    await cover_generation_service.image_model(db=db, user_id=user_id)
    options = {"project_id": payload.project_id, "chapter_id": payload.chapter_id,
               "characters": ids, "description": description}
    task = await background_task_service.create_task(
        user_id=user_id, project_id=payload.project_id, task_type=service.TASK_TYPE, task_input=options, db=db)
    await background_task_service.spawn_background_task(task.id, user_id, service.draw_scene, **options)
    return ScenePictureTask(task_id=task.id)


@router.get("/{picture_id}/image", summary="查看场景图像")
async def get_scene_picture(picture_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    picture = await _picture(picture_id, request, db)
    path = service.picture_path(picture.project_id, picture.id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="图像不存在，请重新绘制")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@router.delete("/{picture_id}", summary="删除场景图像")
async def delete_scene_picture(picture_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    picture = await _picture(picture_id, request, db)
    path = service.picture_path(picture.project_id, picture.id)
    await db.delete(picture)
    await db.commit()
    path.unlink(missing_ok=True)
    return {"message": "图像已删除"}
