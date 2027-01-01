"""AI 撰写角色与组织的外貌描写 API"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_user_id, verify_project_access
from app.api.settings import get_user_ai_service
from app.database import get_db
from app.logger import get_logger
from app.models.character import Character
from app.services import appearance_service
from app.services.ai_service import AIService
from app.utils.sse_response import SSEResponse, create_sse_response, heartbeats_until_done

router = APIRouter(prefix="/characters", tags=["角色外貌"])
logger = get_logger(__name__)

MAX_OTHERS = 8


class AppearanceRequest(BaseModel):
    """The fields as they are in the form: a new character has no record yet, and changes may not be saved."""
    project_id: str = Field(..., description="项目ID")
    character_id: Optional[str] = Field(None, description="正在编辑的角色，新建时为空")
    is_organization: bool = Field(False, description="是否为组织")
    name: Optional[str] = None
    age: Optional[str] = None
    gender: Optional[str] = None
    origin: Optional[str] = Field(None, description="族裔，为空时与项目的设置相同")
    career: Optional[str] = Field(None, description="主职业名称")
    personality: Optional[str] = None
    background: Optional[str] = None
    organization_type: Optional[str] = None
    organization_purpose: Optional[str] = None
    location: Optional[str] = None
    color: Optional[str] = None
    appearance: Optional[str] = Field(None, max_length=4000, description="已有的描写，其中的细节会保留")


@router.post("/appearance", summary="AI撰写外貌描写（流式）")
async def write_appearance(
    payload: AppearanceRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_user_ai_service),
):
    """Returns the text for the form. Nothing is saved."""
    user_id = get_user_id(request)
    project = await verify_project_access(payload.project_id, user_id, db)
    relatives = await appearance_service.blood_relatives(payload.character_id, db)
    result = await db.execute(
        select(Character)
        .where(
            Character.project_id == project.id,
            Character.is_organization.is_not(True),
            Character.id != (payload.character_id or ""),
            func.coalesce(Character.appearance, "") != "",
        )
        .order_by(Character.created_at, Character.id)
    )
    people = result.scalars().all()
    family = [person for person in people if person.id in relatives][:MAX_OTHERS]
    others = [person for person in people if person.id not in relatives][:MAX_OTHERS]
    try:
        prompt = await appearance_service.build_prompt(project, payload, others, user_id, db, family)
    except (ValueError, IndexError) as exc:
        # Only a template edited by the user can be malformed.
        raise HTTPException(status_code=400, detail=f"提示词模板格式错误：{exc}") from exc

    async def stream():
        answer = {}

        async def write():
            answer["appearance"] = await appearance_service.write_appearance(ai_service, prompt, payload.appearance)

        try:
            async for _ in heartbeats_until_done(write()):
                yield await SSEResponse.send_heartbeat()
        except Exception as exc:
            logger.error("Writing the appearance failed: project=%s error=%s", project.id, exc)
            yield await SSEResponse.send_error(str(exc) or type(exc).__name__)
            return
        yield await SSEResponse.send_result(answer)
        yield await SSEResponse.send_done()

    return create_sse_response(stream())
