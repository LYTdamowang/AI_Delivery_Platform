"""知识资产直接导入中心 API（模板 & 五层 AI 约束规则，M4-T1/T2 / P-09 / P-20）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.services.policy_manager import (
    create_policy,
    delete_policy,
    import_policy_file,
    list_policies,
    update_policy,
)
from app.services.template_manager import (
    TemplateSecurityError,
    import_template_git,
    import_template_local,
    import_template_zip,
    list_templates,
    promote_project_to_template,
)

router = APIRouter()


class LocalTemplateImportRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    local_dir: str = Field(..., min_length=1)
    project_kind: str = "web_fullstack"
    showcase_profile: str = "web_app"
    tags: list[str] = Field(default_factory=list)


class GitTemplateImportRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    git_url: str = Field(..., min_length=1)
    project_kind: str = "web_fullstack"
    showcase_profile: str = "web_app"
    tags: list[str] = Field(default_factory=list)


class PromoteTemplateRequest(BaseModel):
    name: str | None = None


class PolicyCreateRequest(BaseModel):
    layer: str = "global"
    title: str = Field(..., min_length=1, max_length=255)
    content_md: str = Field(..., min_length=1)
    match_tags: list[str] = Field(default_factory=list)
    priority: int = 50
    is_enabled: bool = True


class PolicyUpdateRequest(BaseModel):
    layer: str | None = None
    title: str | None = None
    content_md: str | None = None
    match_tags: list[str] | None = None
    priority: int | None = None
    is_enabled: bool | None = None


@router.get("/templates")
def get_templates(
    project_kind: str | None = Query(default=None),
    tags: str | None = Query(default=None),
) -> dict[str, Any]:
    tag_list = [x.strip() for x in tags.split(",") if x.strip()] if tags else None
    items = list_templates(project_kind=project_kind, tags=tag_list)
    return {"total": len(items), "items": items}


@router.post("/templates/import/zip", status_code=201)
async def upload_template_zip(
    name: str = Form(...),
    project_kind: str = Form(default="web_fullstack"),
    showcase_profile: str = Form(default="web_app"),
    tags: str = Form(default=""),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="上传 Zip 文件为空")
    try:
        return import_template_zip(
            name,
            raw,
            project_kind=project_kind,
            showcase_profile=showcase_profile,
            tags=[t.strip() for t in tags.split(",") if t.strip()],
        )
    except TemplateSecurityError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/templates/import/local", status_code=201)
def import_local_template(payload: LocalTemplateImportRequest) -> dict[str, Any]:
    try:
        return import_template_local(
            payload.name,
            payload.local_dir,
            project_kind=payload.project_kind,
            showcase_profile=payload.showcase_profile,
            tags=payload.tags,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/templates/import/git", status_code=201)
def import_git_template(payload: GitTemplateImportRequest) -> dict[str, Any]:
    try:
        return import_template_git(
            payload.name,
            payload.git_url,
            project_kind=payload.project_kind,
            showcase_profile=payload.showcase_profile,
            tags=payload.tags,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/projects/{project_id}/promote-template", status_code=201)
def promote_project(project_id: int, payload: PromoteTemplateRequest | None = None) -> dict[str, Any]:
    try:
        return promote_project_to_template(project_id, payload.name if payload else None)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/policies")
def get_policies(layer: str | None = Query(default=None)) -> dict[str, Any]:
    items = list_policies(layer=layer)
    return {"total": len(items), "items": items}


@router.post("/policies", status_code=201)
def create_policy_api(payload: PolicyCreateRequest) -> dict[str, Any]:
    try:
        return create_policy(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/policies/import", status_code=201)
async def upload_policy_file(
    layer: str = Form(default="global"),
    match_tags: str = Form(default=""),
    priority: int = Form(default=60),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="上传规则文件为空")
    try:
        return import_policy_file(
            file.filename or "policy.md",
            raw,
            layer=layer,
            match_tags=[t.strip() for t in match_tags.split(",") if t.strip()],
            priority=priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/policies/{policy_id}")
def update_policy_api(policy_id: int, payload: PolicyUpdateRequest) -> dict[str, Any]:
    try:
        return update_policy(policy_id, payload.model_dump(exclude_none=True))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/policies/{policy_id}")
def delete_policy_api(policy_id: int) -> dict[str, Any]:
    try:
        delete_policy(policy_id)
        return {"deleted": True, "id": policy_id}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
