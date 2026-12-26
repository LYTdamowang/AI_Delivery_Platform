"""产物多版本血缘、防路径穿越内容读取与独立验证证据 API（M3 / FR-08）。"""

from __future__ import annotations

import mimetypes
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Artifact, ArtifactVersion, Project, VerificationRun
from app.services.qa_reviewer import evaluate_qa_verdict
from app.services.stage_sealer import seal_phase
from app.services.toolchain_detector import sync_project_components
from app.services.verification_runner import run_project_verification

router = APIRouter()


@router.get("/projects/{project_id}/artifacts")
def list_project_artifacts(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        rows = (
            db.query(Artifact)
            .filter(Artifact.project_id == project_id)
            .order_by(Artifact.phase.asc(), Artifact.id.asc())
            .all()
        )
        items = [
            {
                "id": a.id,
                "phase": a.phase,
                "artifact_kind": a.artifact_kind,
                "title": a.title,
                "rel_path": a.rel_path,
                "current_version": a.current_version,
                "is_client_deliverable": a.is_client_deliverable,
                "updated_at": a.updated_at.isoformat() if a.updated_at else None,
            }
            for a in rows
        ]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        grouped.setdefault(it["phase"], []).append(it)
    return {"project_id": project_id, "items": items, "by_phase": grouped}


@router.get("/artifacts/{artifact_id}/content")
def get_artifact_content(artifact_id: int):
    """安全读取产物流（严格校验 resolve().is_relative_to(repo_root) 防路径穿越 403）。"""
    with db_manager.session() as db:
        art = db.get(Artifact, artifact_id)
        if art is None:
            raise HTTPException(status_code=404, detail="产物不存在")
        proj = db.get(Project, art.project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="所属项目不存在")
        repo_root = (storage_manager.data_root / proj.repo_rel_path).resolve()
        rel_path = art.rel_path

    candidate = (repo_root / rel_path).resolve()
    if not candidate.is_relative_to(repo_root):
        raise HTTPException(status_code=403, detail="检测到非法路径穿越，已拦截")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="产物文件在磁盘上不存在")

    mime, _ = mimetypes.guess_type(str(candidate))
    if mime and mime.startswith("image/"):
        return FileResponse(path=str(candidate), media_type=mime)
    return PlainTextResponse(
        content=candidate.read_text(encoding="utf-8", errors="replace"),
        media_type="text/plain; charset=utf-8",
    )


@router.get("/artifacts/{artifact_id}/versions")
def get_artifact_versions(artifact_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        art = db.get(Artifact, artifact_id)
        if art is None:
            raise HTTPException(status_code=404, detail="产物不存在")
        versions = (
            db.query(ArtifactVersion)
            .filter(ArtifactVersion.artifact_id == artifact_id)
            .order_by(ArtifactVersion.version_no.asc())
            .all()
        )
        return {
            "artifact_id": artifact_id,
            "rel_path": art.rel_path,
            "current_version": art.current_version,
            "versions": [
                {
                    "id": v.id,
                    "version_no": v.version_no,
                    "content_sha256": v.content_sha256,
                    "size_bytes": v.size_bytes,
                    "upstream_refs": v.upstream_refs,
                    "git_tag": v.git_tag,
                    "created_at": v.created_at.isoformat() if v.created_at else None,
                }
                for v in versions
            ],
        }


@router.get("/projects/{project_id}/verifications")
def list_verifications(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        rows = (
            db.query(VerificationRun)
            .filter(VerificationRun.project_id == project_id)
            .order_by(VerificationRun.id.desc())
            .all()
        )
        return {
            "project_id": project_id,
            "items": [
                {
                    "id": r.id,
                    "task_id": r.task_id,
                    "component_key": r.component_key,
                    "stage_scope": r.stage_scope,
                    "status": r.status,
                    "commands_executed": r.commands_executed,
                    "junit_summary": r.junit_summary,
                    "screenshot_checks": r.screenshot_checks,
                    "qa_verdict": r.qa_verdict,
                    "evidence_rel_path": r.evidence_rel_path,
                    "evidence_sha256": r.evidence_sha256,
                    "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                }
                for r in rows
            ],
        }


@router.post("/projects/{project_id}/verify")
async def trigger_verification(project_id: int) -> dict[str, Any]:
    try:
        v_res = await run_project_verification(project_id)
        qa_res = evaluate_qa_verdict(project_id, v_res["verification_id"])
        return {**v_res, "qa_verdict": qa_res}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/components/sync")
async def sync_components(project_id: int) -> dict[str, Any]:
    try:
        return {"project_id": project_id, "components": await sync_project_components(project_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/phases/{phase}/seal")
async def seal_project_phase(project_id: int, phase: str) -> dict[str, Any]:
    try:
        return await seal_phase(project_id, phase)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
