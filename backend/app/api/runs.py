"""M1 沙箱探针运行与 AgentRun 黑匣子日志/快照查询 API（FR-03 / FR-05 / FR-08）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.executors import ExecutionRequest, get_executor
from app.models import AgentRun, Project, Task
from app.services.codex_settings import load_codex_settings
from app.services.context_engine import assemble_context
from app.services.event_bus import event_bus
from app.services.run_logger import append_run_log, read_run_logs, run_log_rel_path
from app.services.worktree_guard import worktree_guard

router = APIRouter()


class ProbeRunRequest(BaseModel):
    prompt: str = ""
    phase: str = "requirements"
    agent_role: str = "requirement"
    executor_kind: str | None = None
    resume_thread_id: str | None = None


@router.post("/projects/{project_id}/probe-run")
async def trigger_probe_run(project_id: int, payload: ProbeRunRequest) -> dict[str, Any]:
    """在独立隔离 Worktree 中执行一次单回合 AgentRun（验证 M1 流式输出、MCP 与审批链路）。"""
    cfg = load_codex_settings()
    exec_kind = payload.executor_kind or cfg["executor"]
    executor = get_executor(exec_kind, cli_path=cfg["cli_path"])

    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        task = Task(
            project_id=project_id,
            task_key=f"probe-{uuid.uuid4().hex[:8]}",
            phase=payload.phase,
            role=payload.agent_role,
            title=f"M1 探针回合（{payload.agent_role}）",
            status="running",
        )
        db.add(task)
        db.flush()
        ctx_obj = assemble_context(
            proj,
            phase=payload.phase,
            role=payload.agent_role,
            task=task,
            extra_instructions=payload.prompt,
        )
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        wt_path, branch = worktree_guard.create_worktree(project_id, task.id, repo_path)
        task.worktree_rel_path = to_posix_rel(wt_path, storage_manager.data_root)
        task.branch_name = branch

        manifest = {
            **ctx_obj.context_manifest,
            "model_provider": cfg.get("model_provider") or "default",
            "model": cfg.get("model") or "default",
        }
        run = AgentRun(
            project_id=project_id,
            task_id=task.id,
            executor_kind=exec_kind,
            agent_role=payload.agent_role,
            sandbox_mode="read-only" if payload.agent_role == "qa_reviewer" else "workspace-write",
            status="running",
            policy_snapshot=ctx_obj.policy_snapshot,
            context_manifest=manifest,
        )
        db.add(run)
        db.flush()
        run.run_log_rel_path = run_log_rel_path(project_id, run.id)
        run_id, task_id, sandbox_mode = run.id, task.id, run.sandbox_mode
        db.commit()

    def _on_event(kind: str, message: str, details: dict[str, Any]) -> None:
        event_bus.publish(
            kind,
            message,
            project_id=project_id,
            task_id=task_id,
            agent_run_id=run_id,
            actor=payload.agent_role,
            details=details,
        )

    append_run_log(project_id, run_id, "info", "run.started", f"启动执行器 {exec_kind}", ctx_obj.context_manifest)
    _on_event("agent.started", f"启动 {exec_kind}（{payload.agent_role}）", {"sandbox_mode": sandbox_mode})

    try:
        result = await executor.execute(
            ExecutionRequest(
                run_id=run_id,
                project_id=project_id,
                task_id=task_id,
                worktree_path=str(wt_path),
                prompt=ctx_obj.prompt,
                agent_role=payload.agent_role,
                sandbox_mode=sandbox_mode,
                approval_policy=cfg["approval_policy"],
                resume_thread_id=payload.resume_thread_id,
                model_provider=cfg.get("model_provider") or None,
                model=cfg.get("model") or None,
                timeout_seconds=180.0,
                on_event=_on_event,
            )
        )
    finally:
        worktree_guard.remove_worktree(wt_path, repo_path, branch_name=branch, delete_branch=True)

    with db_manager.session() as db:
        run_row = db.get(AgentRun, run_id)
        task_row = db.get(Task, task_id)
        if run_row is not None:
            run_row.status = result.status.value
            run_row.codex_thread_id = result.thread_id
            run_row.codex_turn_id = result.turn_id
            run_row.input_tokens = result.input_tokens
            run_row.output_tokens = result.output_tokens
            run_row.error_message = result.error_message or None
            run_row.finished_at = datetime.now(UTC)
        if task_row is not None:
            task_row.status = "completed" if result.status.value == "completed" else "failed"
            task_row.completed_at = datetime.now(UTC)
        db.commit()

    append_run_log(project_id, run_id, "info", "run.finished", result.output or result.error_message, {"status": result.status.value})
    return {
        "run_id": run_id,
        "task_id": task_id,
        "status": result.status.value,
        "thread_id": result.thread_id,
        "output": result.output,
        "error_message": result.error_message,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "context_manifest": ctx_obj.context_manifest,
    }


@router.get("/runs/{run_id}/logs")
def get_run_logs(
    run_id: int,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    with db_manager.session() as db:
        run = db.get(AgentRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="AgentRun 不存在")
        pid = run.project_id
    total, entries = read_run_logs(pid, run_id, offset=offset, limit=limit)
    return {"run_id": run_id, "total": total, "offset": offset, "entries": entries}


@router.get("/runs/{run_id}/snapshot")
def get_run_snapshot(run_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        run = db.get(AgentRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="AgentRun 不存在")
        return {
            "id": run.id,
            "project_id": run.project_id,
            "task_id": run.task_id,
            "executor_kind": run.executor_kind,
            "agent_role": run.agent_role,
            "sandbox_mode": run.sandbox_mode,
            "status": run.status,
            "codex_thread_id": run.codex_thread_id,
            "policy_snapshot": run.policy_snapshot,
            "context_manifest": run.context_manifest,
            "trace_summary": run.trace_summary,
            "run_log_rel_path": run.run_log_rel_path,
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
        }
