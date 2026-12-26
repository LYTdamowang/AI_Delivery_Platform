"""双层离线展厅、双轨 Zip 导出、可选远端 Git 同步与效能度量 API（M5）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from app.services.export_packager import (
    SecretLeakBlockedError,
    export_project_bundles,
    resolve_export_file,
)
from app.services.metrics_service import get_global_metrics, get_project_metrics
from app.services.remote_git_sync import (
    ForcePushApprovalRequiredError,
    PlatformRepoCollisionError,
    bind_remote_git,
    get_local_commit_diff,
    get_local_git_overview,
    push_remote_git,
)
from app.services.showcase_assembler import assemble_showcase_html

router = APIRouter()


class ExportRequest(BaseModel):
    bundle_type: str = Field(default="both", description="client | audit | both")


class RemoteGitBindRequest(BaseModel):
    remote_url: str = Field(..., min_length=1)


class RemoteGitPushRequest(BaseModel):
    branch: str = "main"
    force: bool = False


@router.get("/projects/{project_id}/showcase")
def get_project_showcase(project_id: int, format: str = Query(default="html")):
    try:
        res = assemble_showcase_html(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if format == "json":
        return {k: v for k, v in res.items() if k != "html"}
    return HTMLResponse(content=res["html"])


@router.post("/projects/{project_id}/exports", status_code=201)
def create_exports(project_id: int, payload: ExportRequest | None = None) -> dict[str, Any]:
    body = payload or ExportRequest()
    try:
        return export_project_bundles(project_id, body.bundle_type)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SecretLeakBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "findings": exc.findings},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/exports/{export_id}/download")
def download_export(export_id: str):
    try:
        path = resolve_export_file(export_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path=str(path), filename=path.name, media_type="application/zip")


@router.get("/projects/{project_id}/local-git")
def read_local_git_overview(project_id: int, limit: int = Query(default=20, ge=1, le=50)) -> dict[str, Any]:
    try:
        return get_local_git_overview(project_id, limit=limit)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/local-git/commits/{sha}/diff")
def read_local_commit_diff(project_id: int, sha: str) -> dict[str, Any]:
    try:
        return get_local_commit_diff(project_id, sha)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/projects/{project_id}/remote-git")
def set_remote_git(project_id: int, payload: RemoteGitBindRequest) -> dict[str, Any]:
    try:
        return bind_remote_git(project_id, payload.remote_url)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PlatformRepoCollisionError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/projects/{project_id}/remote-git/push")
def trigger_remote_push(project_id: int, payload: RemoteGitPushRequest | None = None) -> dict[str, Any]:
    body = payload or RemoteGitPushRequest()
    try:
        return push_remote_git(project_id, branch=body.branch, force=body.force)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ForcePushApprovalRequiredError as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": str(exc), "inbox_item_id": exc.inbox_item_id},
        ) from exc
    except SecretLeakBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "findings": exc.findings},
        ) from exc
    except (PlatformRepoCollisionError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/metrics/summary")
def metrics_summary() -> dict[str, Any]:
    return get_global_metrics()


@router.get("/projects/{project_id}/metrics")
def project_metrics(project_id: int) -> dict[str, Any]:
    try:
        return get_project_metrics(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
