"""角色与组织图像 API"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_user_id, verify_project_access
from app.database import get_db
from app.models.character import Character
from app.models.project import Project
from app.services import portrait_service
from app.services.background_task_service import background_task_service
from app.services.cover_generation_service import cover_generation_service

router = APIRouter(prefix="/characters", tags=["角色图像"])


class PortraitPrompt(BaseModel):
    prompt: str = Field(..., description="绘制时使用的描述")
    default_prompt: str = Field(..., description="根据角色资料生成的描述")


class PortraitRequest(BaseModel):
    prompt: Optional[str] = Field(None, max_length=4000, description="自定义描述，留空则根据角色资料生成")


class PortraitBatchRequest(BaseModel):
    project_id: str = Field(..., description="项目ID")


class PortraitTask(BaseModel):
    task_id: str
    character_ids: list[str]


async def _character(character_id: str, request: Request, db: AsyncSession) -> tuple[Character, Project]:
    character = await db.get(Character, character_id)
    if not character:
        raise HTTPException(status_code=404, detail="角色不存在")
    return character, await verify_project_access(character.project_id, get_user_id(request), db)


async def _start(
    project_id: str, character_ids: list[str], request: Request, db: AsyncSession, **options
) -> PortraitTask:
    user_id = get_user_id(request)
    # Wrong settings are reported now and not by a task that fails later.
    await cover_generation_service.image_model(db=db, user_id=user_id)
    task = await background_task_service.create_task(
        user_id=user_id,
        project_id=project_id,
        task_type=portrait_service.TASK_TYPE,
        task_input={"character_ids": character_ids, **options},
        db=db,
    )
    await background_task_service.spawn_background_task(
        task.id, user_id, portrait_service.draw_pictures, character_ids, **options
    )
    return PortraitTask(task_id=task.id, character_ids=character_ids)


@router.post("/portraits/batch", response_model=PortraitTask, summary="绘制项目中缺失的图像")
async def draw_missing_portraits(
    payload: PortraitBatchRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    await verify_project_access(payload.project_id, get_user_id(request), db)
    result = await db.execute(
        select(Character.id)
        .where(Character.project_id == payload.project_id, func.coalesce(Character.avatar_url, "") == "")
        .order_by(Character.is_organization, Character.created_at, Character.id)
    )
    character_ids = list(result.scalars())
    if not character_ids:
        raise HTTPException(status_code=400, detail="所有角色和组织都已有图像")
    return await _start(payload.project_id, character_ids, request, db, missing_only=True)


@router.get("/{character_id}/portrait/prompt", response_model=PortraitPrompt, summary="获取图像描述")
async def get_portrait_prompt(character_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    character, project = await _character(character_id, request, db)
    default = await portrait_service.default_prompt(character, project, get_user_id(request), db)
    return PortraitPrompt(prompt=character.avatar_prompt or default, default_prompt=default)


@router.post("/{character_id}/portrait", response_model=PortraitTask, summary="绘制图像")
async def draw_portrait(
    character_id: str, payload: PortraitRequest, request: Request, db: AsyncSession = Depends(get_db)
):
    character, _ = await _character(character_id, request, db)
    return await _start(character.project_id, [character_id], request, db, prompt=(payload.prompt or "").strip() or None)


@router.get("/{character_id}/portrait", summary="查看图像")
async def get_portrait(character_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    await _character(character_id, request, db)
    path = portrait_service.picture_path(character_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="图像不存在，请重新绘制")
    # The address changes with every picture.
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@router.delete("/{character_id}/portrait", summary="删除图像")
async def delete_portrait(character_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    character, _ = await _character(character_id, request, db)
    character.avatar_url = None
    character.avatar_prompt = None
    await db.commit()
    portrait_service.delete_pictures([character_id])
    return {"message": "图像已删除"}
