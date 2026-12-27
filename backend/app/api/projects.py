"""项目管理与多格式无损需求摄入 API（FR-01 / FR-03 / P-08）。"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.models import ActionInboxItem, AgentRun, Artifact, Event, Project, Task, VerificationRun
from app.services.pipeline_coordinator import pipeline_coordinator
from app.services.document_ingestor import (
    ScannedDocumentEmptyError,
    UnsupportedDocumentError,
    ingest_requirement_bytes,
    ingest_requirement_text,
    list_project_tocs,
)
from app.services.event_bus import event_bus
from app.services.template_manager import apply_template_to_repo
from app.services.worktree_guard import worktree_guard

router = APIRouter(prefix="/projects")


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    autonomy_mode: str = "auto_pilot"  # auto_pilot | milestone_gated | step_by_step
    showcase_profile: str = "web_app"  # web_app | mobile_app | backend_api | cli_or_agent
    priority: int = 0
    template_id: int | None = None
    due_date: str | None = None
    requirement_text: str = ""


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    autonomy_mode: str | None = None
    showcase_profile: str | None = None
    priority: int | None = None
    due_date: str | None = None


class RequirementTextRequest(BaseModel):
    text: str = Field(..., min_length=1)
    filename: str = "requirement.md"


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()
    return s[:64] or "project"


def _project_dict(p: Project) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "slug": p.slug,
        "lifecycle_status": p.lifecycle_status,
        "current_phase": p.current_phase,
        "autonomy_mode": p.autonomy_mode,
        "showcase_profile": p.showcase_profile,
        "priority": p.priority,
        "template_id": p.template_id,
        "remote_git_url": p.remote_git_url,
        "due_date": p.due_date.isoformat() if p.due_date else None,
        "repo_rel_path": p.repo_rel_path,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


@router.get("/overview")
def projects_overview() -> dict[str, Any]:
    with db_manager.session() as db:
        projects = db.query(Project).order_by(Project.id.desc()).all()
        pids = [p.id for p in projects]
        tasks_by_pid: dict[int, list[Task]] = {pid: [] for pid in pids}
        inbox_counts: dict[int, int] = {}
        art_counts: dict[int, int] = {}
        token_totals: dict[int, int] = {}
        last_verify: dict[int, str] = {}
        last_event: dict[int, Event] = {}
        last_err: dict[int, str] = {}
        if pids:
            for t in db.query(Task).filter(Task.project_id.in_(pids)).order_by(Task.id.asc()).all():
                tasks_by_pid[t.project_id].append(t)
            for pid, cnt in (
                db.query(ActionInboxItem.project_id, func.count(ActionInboxItem.id))
                .filter(ActionInboxItem.project_id.in_(pids), ActionInboxItem.status == "open")
                .group_by(ActionInboxItem.project_id)
                .all()
            ):
                inbox_counts[pid] = int(cnt)
            for pid, cnt in db.query(Artifact.project_id, func.count(Artifact.id)).filter(Artifact.project_id.in_(pids)).group_by(Artifact.project_id).all():
                art_counts[pid] = int(cnt)
            for r in db.query(AgentRun).filter(AgentRun.project_id.in_(pids)).order_by(AgentRun.id.desc()).all():
                token_totals[r.project_id] = token_totals.get(r.project_id, 0) + int(r.input_tokens or 0) + int(r.output_tokens or 0)
                if r.status == "failed" and r.error_message and r.project_id not in last_err:
                    last_err[r.project_id] = r.error_message[:160]
            for v in db.query(VerificationRun).filter(VerificationRun.project_id.in_(pids)).order_by(VerificationRun.id.desc()).all():
                last_verify.setdefault(v.project_id, v.status)
            for e in db.query(Event).filter(Event.project_id.in_(pids)).order_by(Event.id.desc()).limit(300).all():
                if e.project_id is not None and e.project_id not in last_event:
                    last_event[e.project_id] = e

        items: list[dict[str, Any]] = []
        for p in projects:
            ptasks = tasks_by_pid.get(p.id, [])
            completed_cnt = sum(1 for t in ptasks if t.status == "completed")
            open_inbox = inbox_counts.get(p.id, 0)
            active_t = next((t for t in ptasks if t.status == "running"), None)
            failed_t = next((t for t in ptasks if t.status == "failed"), None)
            review_t = next((t for t in ptasks if t.status == "awaiting_review"), None)
            is_bg = pipeline_coordinator.is_project_running(p.id)
            if is_bg or active_t is not None:
                c_status = "running"
            elif open_inbox > 0 or review_t is not None:
                c_status = "waiting_human"
            elif failed_t is not None:
                c_status = "failed"
            elif p.lifecycle_status == "paused":
                c_status = "paused"
            elif ptasks and completed_cnt == len(ptasks):
                c_status = "completed"
            else:
                c_status = "idle"
            ev = last_event.get(p.id)
            items.append(
                {
                    **_project_dict(p),
                    "computed_status": c_status,
                    "task_count": len(ptasks),
                    "completed_task_count": completed_cnt,
                    "open_inbox_count": open_inbox,
                    "artifact_count": art_counts.get(p.id, 0),
                    "active_task_title": active_t.title if active_t else (review_t.title if review_t else ""),
                    "active_agent_role": active_t.role if active_t else "",
                    "total_tokens": token_totals.get(p.id, 0),
                    "last_verification_status": last_verify.get(p.id, ""),
                    "latest_activity_summary": ev.summary if ev else "",
                    "latest_activity_at": ev.created_at.isoformat() if (ev and ev.created_at) else None,
                    "error_summary": last_err.get(p.id, "") if c_status == "failed" else "",
                }
            )
        return {"total": len(projects), "items": items}


@router.post("", status_code=201)
def create_project(payload: ProjectCreateRequest) -> dict[str, Any]:
    slug = _slugify(payload.name)
    with db_manager.session() as db:
        proj = Project(
            name=payload.name.strip(),
            slug=slug,
            autonomy_mode=payload.autonomy_mode,
            showcase_profile=payload.showcase_profile,
            priority=payload.priority,
            template_id=payload.template_id,
            due_date=datetime.fromisoformat(payload.due_date) if payload.due_date else None,
            repo_rel_path="pending",
        )
        db.add(proj)
        db.flush()
        repo_path = worktree_guard.init_project_repo(proj.id, slug)
        proj.repo_rel_path = to_posix_rel(repo_path, storage_manager.data_root)
        db.commit()
        db.refresh(proj)

    if payload.template_id is not None:
        apply_template_to_repo(payload.template_id, repo_path)

    event_bus.publish(
        "project.created",
        f"创建项目「{proj.name}」并初始化隔离 Git 仓库",
        project_id=proj.id,
        actor="platform",
        why_reason=f"巡航模式={proj.autonomy_mode}，展示形态={proj.showcase_profile}",
        next_action="上传需求文档或输入需求文本启动分析",
        details={"repo_rel_path": proj.repo_rel_path},
    )

    if payload.requirement_text.strip():
        ingest_requirement_text(proj, payload.requirement_text.strip())
    return _project_dict(proj)


@router.get("/{project_id}")
def get_project(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        data = _project_dict(proj)
    data["tocs"] = list_project_tocs(project_id)
    return data


@router.patch("/{project_id}")
def update_project(project_id: int, payload: ProjectUpdateRequest) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        if payload.name is not None:
            proj.name = payload.name.strip()
        if payload.autonomy_mode is not None:
            proj.autonomy_mode = payload.autonomy_mode
        if payload.showcase_profile is not None:
            proj.showcase_profile = payload.showcase_profile
        if payload.priority is not None:
            proj.priority = payload.priority
        if payload.due_date is not None:
            proj.due_date = datetime.fromisoformat(payload.due_date) if payload.due_date else None
        db.commit()
        db.refresh(proj)
        return _project_dict(proj)


@router.delete("/{project_id}")
def archive_and_delete_project(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        slug = proj.slug
        db.delete(proj)
        db.commit()
    quarantine_path = None
    if repo_path.exists() and repo_path.is_relative_to(storage_manager.data_root.resolve()):
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        dest = storage_manager.quarantine_dir / f"archived_proj_{project_id}_{slug}_{ts}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(repo_path), str(dest))
        quarantine_path = to_posix_rel(dest, storage_manager.data_root)
    return {"deleted": True, "project_id": project_id, "archived_repo_rel_path": quarantine_path}


@router.post("/{project_id}/requirements/text")
def submit_requirement_text(project_id: int, payload: RequirementTextRequest) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    res = ingest_requirement_text(proj, payload.text, payload.filename)
    event_bus.publish(
        "requirement.ingested",
        f"已无损摄入文本需求（{res.total_chars} 字 / {res.section_count} 章）",
        project_id=project_id,
        actor="DocumentIngestor",
        why_reason="提交原始需求文本并建立章节 TOC 索引",
        next_action="可启动需求分析或继续上传补充文档",
        details={"doc_id": res.doc_id, "raw_rel_path": res.raw_rel_path},
    )
    return {
        "doc_id": res.doc_id,
        "raw_rel_path": res.raw_rel_path,
        "extracted_rel_path": res.extracted_rel_path,
        "total_chars": res.total_chars,
        "section_count": res.section_count,
    }


@router.post("/{project_id}/requirements/upload")
async def upload_requirement_file(project_id: int, file: UploadFile = File(...)) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="上传文件为空")
    try:
        res = ingest_requirement_bytes(proj, file.filename or "requirement.md", content)
    except (UnsupportedDocumentError, ScannedDocumentEmptyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    event_bus.publish(
        "requirement.ingested",
        f"已无损摄入需求文件「{file.filename}」（{res.total_chars} 字 / {res.section_count} 章）",
        project_id=project_id,
        actor="DocumentIngestor",
        why_reason="离线提取 Markdown 副产物并构建 TOC 索引，杜绝静默截断",
        next_action="可查看章节 TOC 或启动 Agent 读取分析",
        details={"doc_id": res.doc_id, "raw_rel_path": res.raw_rel_path, "is_image": res.is_image},
    )
    return {
        "doc_id": res.doc_id,
        "raw_rel_path": res.raw_rel_path,
        "extracted_rel_path": res.extracted_rel_path,
        "total_chars": res.total_chars,
        "section_count": res.section_count,
        "is_image": res.is_image,
    }


@router.get("/{project_id}/requirements/toc")
def get_requirement_tocs(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    return {"project_id": project_id, "documents": list_project_tocs(project_id)}
