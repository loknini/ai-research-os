"""当前空间的个人指令技能与版本历史。"""
from __future__ import annotations

from collections.abc import Awaitable
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .. import db
from ..core.errors import APIError
from ..deps import get_space_id

router = APIRouter(prefix="/api/personal-skills", tags=["personal-skills"])
VersionNumber = Annotated[int, Path(ge=1, le=2**63 - 1)]


class SkillContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=512)
    instructions: str = Field(min_length=1, max_length=16_000)
    enabled: StrictBool = True


class ExpectedVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expectedVersion: int = Field(strict=True, ge=1, le=2**63 - 1)


class SkillUpdate(SkillContent, ExpectedVersion):
    enabled: StrictBool


def _not_found() -> APIError:
    return APIError("当前空间找不到该技能或版本。", code="PERSONAL_SKILL_NOT_FOUND", status_code=404)


async def _saved(operation: Awaitable[dict]) -> dict:
    try:
        return {"success": True, "skill": await operation}
    except db.database.PersonalSkillConflict as exc:
        raise APIError(str(exc), code=exc.code, status_code=409) from exc
    except db.database.PersonalSkillNotFound as exc:
        raise _not_found() from exc


@router.get("")
async def list_skills(space_id: str = Depends(get_space_id)):
    return {"success": True, "skills": await db.database.list_personal_skills(space_id)}


@router.post("", status_code=201)
async def create(req: SkillContent, space_id: str = Depends(get_space_id)):
    return await _saved(db.database.create_personal_skill(space_id, **req.model_dump()))


@router.get("/{skill_id}")
async def detail(skill_id: str, space_id: str = Depends(get_space_id)):
    skill = await db.database.get_personal_skill(space_id, skill_id)
    if skill is None:
        raise _not_found()
    return {"success": True, "skill": skill}


@router.put("/{skill_id}")
async def update(skill_id: str, req: SkillUpdate, space_id: str = Depends(get_space_id)):
    return await _saved(db.database.update_personal_skill(
        space_id, skill_id, expected_version=req.expectedVersion, **req.model_dump(exclude={"expectedVersion"}),
    ))


@router.get("/{skill_id}/versions")
async def history(skill_id: str, space_id: str = Depends(get_space_id)):
    versions = await db.database.list_personal_skill_versions(space_id, skill_id)
    if versions is None:
        raise _not_found()
    return {"success": True, "versions": versions}


@router.get("/{skill_id}/versions/{version}")
async def version_detail(skill_id: str, version: VersionNumber, space_id: str = Depends(get_space_id)):
    item = await db.database.get_personal_skill_version(space_id, skill_id, version)
    if item is None:
        raise _not_found()
    return {"success": True, "version": item}


@router.post("/{skill_id}/versions/{version}/restore")
async def restore(skill_id: str, version: VersionNumber, req: ExpectedVersion, space_id: str = Depends(get_space_id)):
    return await _saved(db.database.restore_personal_skill(
        space_id, skill_id, expected_version=req.expectedVersion, version=version,
    ))
