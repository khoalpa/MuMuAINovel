"""项目封面生成与下载 API"""
from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_user_id, verify_project_access
from app.database import get_db
from app.services import project_cover_service
from app.services.cover_generation_service import cover_generation_service

router = APIRouter(prefix="/projects", tags=["项目封面"])

MAX_PROMPT = 8000


class CoverPromptRequest(BaseModel):
    character_ids: list[str] | None = Field(
        None, max_length=project_cover_service.MAX_CHARACTERS, description="封面上的角色和组织，留空则沿用上次的选择或自动选择")
    prompt: str | None = Field(None, max_length=MAX_PROMPT, description="用户修改过的提示词，其中的角色部分会随选择更新")
    people: str | None = Field(None, max_length=MAX_PROMPT, description="该提示词原有的角色部分")


class CoverPrompt(BaseModel):
    prompt: str = Field(..., description="绘制时使用的提示词")
    default_prompt: str = Field(..., description="根据作品、角色和组织生成的提示词")
    people: str = Field(..., description="提示词中的角色部分")
    character_ids: list[str]
    app_sets_title: bool = Field(..., description="书名由应用印到图上，而不是由模型绘制")


class CoverGenerateRequest(BaseModel):
    overwrite: bool = Field(default=True, description="是否覆盖已有封面")
    character_ids: list[str] | None = Field(None, max_length=project_cover_service.MAX_CHARACTERS)
    prompt: str | None = Field(None, max_length=MAX_PROMPT, description="用户确认的提示词，留空则自动生成")


class CoverGenerateResponse(BaseModel):
    project_id: str
    cover_status: str
    cover_image_url: str | None = None
    cover_prompt: str | None = None
    provider: str | None = None
    model: str | None = None
    message: str


@router.post("/{project_id}/cover/prompt", response_model=CoverPrompt, summary="获取封面提示词，供用户确认")
async def draft_project_cover(
    project_id: str,
    payload: CoverPromptRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_user_id(request)
    project = await verify_project_access(project_id, user_id, db)
    draft = await project_cover_service.draft_cover(db=db, user_id=user_id, project=project, **payload.model_dump())
    return CoverPrompt(**{name: getattr(draft, name) for name in CoverPrompt.model_fields})


@router.post("/{project_id}/cover/generate", response_model=CoverGenerateResponse, summary="生成项目封面")
async def generate_project_cover(
    project_id: str,
    payload: CoverGenerateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = get_user_id(request)
    project = await verify_project_access(project_id, user_id, db)
    result = await project_cover_service.generate_cover(
        db=db, user_id=user_id, project=project, **payload.model_dump())
    return CoverGenerateResponse(**result)


@router.get("/{project_id}/cover/download", summary="下载项目封面")
async def download_project_cover(
    project_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    user_id = getattr(request.state, "user_id", None)
    if not user_id:
        raise HTTPException(status_code=401, detail="未登录")

    project, file_path = await cover_generation_service.get_cover_download_path(
        db=db,
        user_id=user_id,
        project_id=project_id,
    )
    suffix = file_path.suffix or ".png"
    filename = f"{project.title}-cover{suffix}"
    return FileResponse(path=file_path, filename=filename, media_type="application/octet-stream")
