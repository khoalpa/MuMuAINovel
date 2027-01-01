"""越南语人物称呼（xưng hô）API：称呼表、缺少档案的亲属、章节称呼检查"""
import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import get_user_id, verify_project_access
from app.api.settings import get_user_ai_service
from app.database import get_db
from app.logger import get_logger
from app.models.address_term import AddressTerm
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.outline import Outline
from app.models.project import Project
from app.models.relationship import CharacterRelationship
from app.services import address_check
from app.services.address_terms import Story, is_vietnamese, split_terms
from app.services.ai_service import AIService
from app.services.appearance_service import is_blood
from app.services.prompt_language import count_words
from app.utils.sse_response import SSEResponse, create_sse_response, heartbeats_until_done

router = APIRouter(prefix="/address-terms", tags=["人物称呼"])
logger = get_logger(__name__)


class TermsUpdate(BaseModel):
    speaker_id: str
    listener_id: str
    from_chapter: int = Field(1, ge=1, description="从第几章开始使用")
    own: str = Field(..., max_length=100, description="自称，逗号分隔")
    call: str = Field(..., max_length=100, description="对对方的称呼，逗号分隔")


class RelativeCreate(BaseModel):
    owner_id: str
    kin: str = Field(..., max_length=20, description="与该角色的关系，如 mẹ")


class LineDecision(BaseModel):
    id: str
    text: Optional[str] = Field(None, min_length=1, max_length=4000, description="替换后的句子；为空时保留原句")


async def _overview(db: AsyncSession, project: Project) -> dict:
    """The table of a story and the relatives in its plans and chapters that have no profile."""
    story = await Story.load(db, project)
    outlines = (await db.execute(select(Outline.content, Outline.structure).where(Outline.project_id == project.id))).all()
    chapters = (await db.execute(select(Chapter.expansion_plan, Chapter.content).where(Chapter.project_id == project.id))).all()
    # Plans are stored as JSON, where "ẹ" can be written as an escape sequence.
    texts = [text if not text.startswith("{") else json.dumps(_parsed(text), ensure_ascii=False)
             for row in (*outlines, *chapters) for text in row if text]
    relatives, _ = story.relatives("\n".join(texts))

    def row(pair, terms, **values):
        speaker, listener = pair
        return {"speaker_id": speaker, "speaker": story.people[speaker].name,
                "listener_id": listener, "listener": story.people[listener].name,
                "own": ", ".join(terms.own), "call": ", ".join(terms.call), "sure": terms.sure, **values}

    manual = {(o.speaker_id, o.listener_id) for o in story.overrides if (o.from_chapter or 1) == 1}
    rows = [row(pair, terms, id=None, from_chapter=1) for pair, terms in story.words.items() if pair not in manual]
    for override in story.overrides:
        pair = override.speaker_id, override.listener_id
        rows.append({**row(pair, story.terms(override.from_chapter)[pair]), "id": override.id, "from_chapter": override.from_chapter})
    return {
        "vietnamese": any(is_vietnamese(text) for text in (project.description, project.theme, *texts[:5])),
        "terms": sorted(rows, key=lambda r: (*sorted((r["speaker"], r["listener"])), r["from_chapter"], r["speaker"])),
        "relatives": [{"kin": r.kin, "owner_id": r.owner.id, "owner": r.owner.name, "name": r.person.name} for r in relatives],
    }


def _parsed(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


@router.get("/project/{project_id}", summary="获取称呼表")
async def get_terms(project_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    return await _overview(db, await verify_project_access(project_id, get_user_id(request), db))


@router.put("/project/{project_id}", summary="设定一个方向的称呼")
async def set_terms(project_id: str, payload: TermsUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    project = await verify_project_access(project_id, get_user_id(request), db)
    own, call = (", ".join(split_terms(text)) for text in (payload.own, payload.call))
    if not own or not call:
        raise HTTPException(status_code=400, detail="请填写自称和对对方的称呼")
    people = (await db.execute(select(Character.id).where(
        Character.project_id == project.id, Character.is_organization.is_not(True),
        Character.id.in_([payload.speaker_id, payload.listener_id]),
    ))).scalars().all()
    if len(people) != 2:
        raise HTTPException(status_code=400, detail="请选择两个不同的角色")
    key = dict(project_id=project.id, speaker_id=payload.speaker_id, listener_id=payload.listener_id, from_chapter=payload.from_chapter)
    terms = (await db.execute(select(AddressTerm).filter_by(**key))).scalar_one_or_none()
    if not terms:
        terms = AddressTerm(**key)
        db.add(terms)
    terms.own_terms, terms.call_terms = own, call
    await db.commit()
    return await _overview(db, project)


@router.delete("/{terms_id}", summary="删除设定的称呼，恢复自动推断")
async def delete_terms(terms_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    terms = await db.get(AddressTerm, terms_id)
    if not terms:
        raise HTTPException(status_code=404, detail="称呼设定不存在")
    project = await verify_project_access(terms.project_id, get_user_id(request), db)
    await db.delete(terms)
    await db.commit()
    return await _overview(db, project)


@router.post("/project/{project_id}/relatives", summary="为只以关系提到的亲属创建档案")
async def create_relative(project_id: str, payload: RelativeCreate, request: Request, db: AsyncSession = Depends(get_db)):
    """Creates "Mẹ của Linh" with the relation that says so. The user fills in the rest."""
    project = await verify_project_access(project_id, get_user_id(request), db)
    found = next((r for r in (await _overview(db, project))["relatives"]
                  if r["owner_id"] == payload.owner_id and r["kin"] == payload.kin), None)
    if not found:
        raise HTTPException(status_code=404, detail="故事中没有这位亲属，或其档案已存在")
    male = payload.kin.split()[0] in ("bố", "cha", "ông")
    owner = await db.get(Character, payload.owner_id)
    character = Character(project_id=project.id, name=found["name"], gender="男" if male else "女",
                          origin=owner.origin if is_blood(payload.kin) else None,
                          is_organization=False, role_type="supporting")
    db.add(character)
    await db.flush()
    db.add(CharacterRelationship(project_id=project.id, character_from_id=payload.owner_id, character_to_id=character.id,
                                 relationship_name=payload.kin, source="manual"))
    await db.commit()
    return await _overview(db, project)


async def _own_chapter(chapter_id: str, request: Request, db: AsyncSession) -> tuple[Chapter, Project]:
    chapter = await db.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="章节不存在")
    return chapter, await verify_project_access(chapter.project_id, get_user_id(request), db)


def _count_again(chapter: Chapter, project: Project) -> None:
    before, chapter.word_count = chapter.word_count or 0, count_words(chapter.content)
    project.current_words = (project.current_words or 0) - before + chapter.word_count


def _result(chapter: Chapter) -> dict:
    return {"report": chapter.address_report, "content": chapter.content, "word_count": chapter.word_count}


@router.get("/chapter/{chapter_id}", summary="获取章节的称呼检查结果")
async def get_check(chapter_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    return _result((await _own_chapter(chapter_id, request, db))[0])


@router.post("/chapter/{chapter_id}/check", summary="检查章节中的称呼（流式）")
async def check_chapter(
    chapter_id: str, request: Request, db: AsyncSession = Depends(get_db), ai_service: AIService = Depends(get_user_ai_service),
):
    """Corrects the lines that are certain and stores a report with the others."""
    chapter, project = await _own_chapter(chapter_id, request, db)
    content = chapter.content or ""
    if not is_vietnamese(content):
        raise HTTPException(status_code=400, detail="称呼检查只适用于越南语正文")

    async def stream():
        try:
            checking = asyncio.ensure_future(address_check.run(ai_service, db, project, chapter, content))
            async for _ in heartbeats_until_done(checking):
                yield await SSEResponse.send_heartbeat()
            text, report = checking.result()
            await db.commit()  # a new transaction sees what was saved meanwhile
            await db.refresh(chapter)
            await db.refresh(project)
            if (chapter.content or "") != content:
                yield await SSEResponse.send_error("检查期间章节内容已更改，请重新检查")
                return
            chapter.content, chapter.address_check = text, report
            _count_again(chapter, project)
            await db.commit()
            await db.refresh(chapter)
        except Exception as exc:
            logger.error("Checking the forms of address failed: chapter=%s error=%s", chapter_id, exc)
            yield await SSEResponse.send_error(str(exc) or type(exc).__name__)
            return
        yield await SSEResponse.send_result(_result(chapter))
        yield await SSEResponse.send_done()

    return create_sse_response(stream())


@router.post("/chapter/{chapter_id}/resolve", summary="处理一句待确认或已修正的对白")
async def resolve_line(chapter_id: str, payload: LineDecision, request: Request, db: AsyncSession = Depends(get_db)):
    chapter, project = await _own_chapter(chapter_id, request, db)
    if not address_check.resolve(chapter, payload.id, payload.text):
        raise HTTPException(status_code=404, detail="这句对白已被修改或删除")
    _count_again(chapter, project)
    await db.commit()
    await db.refresh(chapter)
    return _result(chapter)
