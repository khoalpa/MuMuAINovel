"""What goes on a cover: the characters and organizations, and the prompt the user confirms before drawing."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.character import Character
from app.models.project import Project
from app.models.relationship import Organization, OrganizationMember
from app.services.cover_generation_service import cover_generation_service
from app.services.portrait_service import reference_picture
from app.services.prompt_service import PromptService

MAX_CHARACTERS = 4  # each one is a picture for the model to look at, which takes time and memory
DEFAULT_PEOPLE = 2  # with three, the local model often drew one of them twice


@dataclass
class CoverDraft:
    prompt: str
    default_prompt: str
    people: str  # the part of the prompt about the characters, as it stands in default_prompt
    character_ids: list[str]
    app_sets_title: bool
    references: list[bytes] = field(default_factory=list, repr=False)


def _names(text: str, name: str) -> bool:
    """Whether a text names somebody. "An" must not be found in "Anh", but Chinese has no spaces between words."""
    if re.search("[\u3400-\u9fff]", name):
        return name in text
    return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


async def _default_cast(project: Project, characters: list[Character], db: AsyncSession) -> list[str]:
    """The protagonists and whoever the blurb names, at the place of the organization they belong to."""
    blurb = f"{project.title}\n{project.description or ''}"
    people = [item for item in characters if not item.is_organization]
    chosen = [item for item in people if item.role_type == "protagonist"]
    chosen += [item for item in people if item not in chosen and _names(blurb, item.name)]
    cast = [item.id for item in (chosen or people[:1])[:DEFAULT_PEOPLE]]
    place = next((item.id for item in characters if item.is_organization and _names(blurb, item.name)), None)
    if not place and cast:
        place = await db.scalar(
            select(Organization.character_id)
            .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
            .where(Organization.project_id == project.id, OrganizationMember.character_id == cast[0],
                   OrganizationMember.status == "active")
            .order_by(OrganizationMember.rank.desc(), Organization.power_level.desc(), Organization.id)
            .limit(1)
        )
    return cast + ([place] if place else [])


def _replace_people(prompt: str, before: str, after: str) -> str:
    """A prompt changed by the user names the characters chosen now, unless the user changed that part as well."""
    if before:
        prompt = prompt.replace(before, after)
    elif after:
        prompt = f"{prompt}\n\n{after}"
    return re.sub(r"\n{3,}", "\n\n", prompt).strip()


async def draft_cover(
    *,
    db: AsyncSession,
    user_id: str,
    project: Project,
    character_ids: Optional[list[str]] = None,
    prompt: Optional[str] = None,
    people: Optional[str] = None,
) -> CoverDraft:
    """The prompt for a cover. Without character_ids it continues from the last cover that was confirmed.

    prompt is a text changed by the user, and people the part about the characters it was made with.
    """
    provider, _ = await cover_generation_service.image_model(db=db, user_id=user_id)
    result = await db.execute(
        select(Character).where(Character.project_id == project.id).order_by(Character.created_at, Character.id))
    characters = {item.id: item for item in result.scalars()}

    if character_ids is None:
        last = json.loads(project.cover_request or "{}")
        kept = [key for key in last.get("character_ids", []) if key in characters]
        if last and (kept or not last["character_ids"]):
            character_ids = kept
            prompt, people = prompt or last.get("prompt"), people or last.get("people")
        else:
            character_ids = await _default_cast(project, list(characters.values()), db)
    elif any(key not in characters for key in character_ids):
        raise HTTPException(status_code=404, detail="角色不存在")

    # People first: the place they are in is the last picture the prompt names.
    cast = sorted((characters[key] for key in dict.fromkeys(character_ids)), key=lambda item: bool(item.is_organization))
    pictures = {item.id: await asyncio.to_thread(reference_picture, item) for item in cast}
    block = PromptService.cover_people(
        shown=[item for item in cast if pictures[item.id]],
        described=[item for item in cast if not pictures[item.id]],
    )
    app_sets_title = cover_generation_service.app_sets_title(provider, project)
    try:
        default = await PromptService.build_novel_cover_prompt(
            project, people=block, user_id=user_id, db=db, with_title=not app_sets_title)
    except (ValueError, IndexError) as exc:
        # Only a template edited by the user can be malformed.
        raise HTTPException(status_code=400, detail=f"提示词模板格式错误：{exc}") from exc
    return CoverDraft(
        prompt=_replace_people(prompt, people or "", block) if prompt and prompt.strip() else default,
        default_prompt=default,
        people=block,
        character_ids=[item.id for item in cast],
        app_sets_title=app_sets_title,
        references=[pictures[item.id] for item in cast if pictures[item.id]],
    )


async def generate_cover(
    *,
    db: AsyncSession,
    user_id: str,
    project: Project,
    overwrite: bool = True,
    character_ids: Optional[list[str]] = None,
    prompt: Optional[str] = None,
) -> dict:
    """Draw the cover with exactly the prompt the user confirmed, or with the one draft_cover() proposes."""
    draft = await draft_cover(db=db, user_id=user_id, project=project, character_ids=character_ids)
    prompt = (prompt or "").strip() or draft.prompt
    # An unchanged prompt is not stored, so that it keeps following the story and the characters.
    request = {"character_ids": draft.character_ids}
    if prompt != draft.default_prompt:
        request.update(prompt=prompt, people=draft.people)
    return await cover_generation_service.generate_cover(
        db=db,
        user_id=user_id,
        project_id=project.id,
        overwrite=overwrite,
        prompt=prompt,
        references=draft.references,
        request=json.dumps(request, ensure_ascii=False),
    )
