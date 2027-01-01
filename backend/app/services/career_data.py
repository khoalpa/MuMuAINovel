"""Repair careers written by a model, both before saving them and after loading them.

A small model sometimes breaks one field name, such as {"level": 4, " \"name": "..."}.
Everything that reads or saves careers goes through here, so that one bad stage cannot
make the whole career list fail to load.
"""
import json
import re
from typing import Any, Iterable

from app.logger import get_logger
from app.services.json_helper import as_text
from app.services.prompt_language import tr

logger = get_logger(__name__)


def _load(value: Any, kind: type) -> Any:
    """Stored JSON or already parsed data as the given type; empty when it is something else."""
    if isinstance(value, str) and value.strip():
        try:
            value = json.loads(value)
        except json.JSONDecodeError as e:
            logger.warning(f"职业数据不是有效的JSON，已忽略: {e}")
    return value if isinstance(value, kind) else kind()


def _clean_keys(data: dict) -> dict[str, Any]:
    """Remove the quotes, spaces and punctuation a broken reply leaves around field names."""
    result: dict[str, Any] = {}
    for key, value in data.items():
        key = str(key).strip(" \t\r\n\"'`“”‘’:：,，")
        if key and result.get(key) in (None, ""):
            result[key] = value
    return result


def _number(value: Any) -> int | None:
    """4, "4" and "Cấp 4" are all 4."""
    match = re.search(r"\d+", str(value))
    return int(match.group()) if match else None


def career_stages(value: Any) -> list[dict[str, Any]]:
    """Stages that always have a whole-number level, a name and a description."""
    stages = []
    for position, item in enumerate(_load(value, list), 1):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            continue
        stage = _clean_keys(item)
        level = _number(stage.get("level"))
        if level is None:
            level = position
        stage["level"] = level
        stage["name"] = as_text(stage.get("name")) or tr("第{0}阶", level)
        stage["description"] = as_text(stage.get("description")) or ""
        stages.append(stage)
    return stages


def career_bonuses(value: Any) -> dict[str, str] | None:
    """Attribute bonuses as text, or None when there are none."""
    bonuses = _clean_keys(_load(value, dict))
    return {key: as_text(item) or "" for key, item in bonuses.items()} or None


def clean_career_system(data: dict) -> dict[str, list[dict[str, Any]]]:
    """The careers in a parsed reply, ready to save.

    A name or max_stage that cannot be used is left out, so the caller's default applies.
    """
    data = _clean_keys(data)
    system: dict[str, list[dict[str, Any]]] = {}
    for group in ("main_careers", "sub_careers"):
        system[group] = []
        for item in _load(data.get(group), list):
            if not isinstance(item, dict):
                continue
            career = _clean_keys(item)
            career["stages"] = career_stages(career.get("stages"))
            career["attribute_bonuses"] = career_bonuses(career.get("attribute_bonuses"))
            for field, usable in (("name", as_text(career.pop("name", None))), ("max_stage", _number(career.pop("max_stage", None)))):
                if usable:
                    career[field] = usable
            system[group].append(career)
    return system


def assigned_careers(assignment: Any, careers: Iterable[Any]) -> tuple[tuple[Any, int] | None, list[tuple[Any, int]]]:
    """The main career and up to two sub careers a reply gives a character, each with its stage.

    A model sometimes swaps the two kinds, so the type of the saved career decides where it
    goes, not the field it was written in. Forms and saving only accept the matching type.
    """
    by_name: dict[str, dict[str, Any]] = {}
    for career in careers:
        by_name.setdefault(career.name.strip(), {})[career.type] = career

    assignment = _clean_keys(_load(assignment, dict))
    wanted = [("main", assignment.get("main_career"), assignment.get("main_stage"))]
    for item in _load(assignment.get("sub_careers"), list):
        item = _clean_keys(item) if isinstance(item, dict) else {"career": item}
        wanted.append(("sub", item.get("career"), item.get("stage")))

    found: dict[str, list[tuple[Any, int]]] = {"main": [], "sub": []}
    for field, name, stage in wanted:
        name = (as_text(name) or "").strip()
        if not name:
            continue
        types = by_name.get(name, {})
        career = types.get(field) or next(iter(types.values()), None)
        if career is None:
            logger.warning(f"  ⚠️ 职业不存在：{name}")
            continue
        chosen = found[career.type]
        if any(other is career for other, _ in chosen):
            continue
        if len(chosen) == (1 if career.type == "main" else 2):
            logger.warning(f"  ⚠️ 职业数量已达上限，已忽略：{name}")
            continue
        chosen.append((career, max(1, min(_number(stage) or 1, career.max_stage or 1))))
    return next(iter(found["main"]), None), found["sub"]
