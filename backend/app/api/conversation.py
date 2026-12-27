"""项目级 Codex 实时对话与统一交互路由 API（v2.1）。

提供类似 Codex App 的完整项目会话视角：
- `GET /projects/{project_id}/conversation`：聚合最近 AgentRun 的 jsonl 结构化记录、
  当前活跃任务与待处理交互式审批/提问卡片；
- `POST /projects/{project_id}/chat`：单一交互入口，自动判定：
  1. 有待回答提问（user_input / clarification）→ 直接回复并唤醒；
  2. 有运行中 Codex Turn → `turn/steer` 实时插话纠偏；
  3. 尚无需求与任务 → 自动摄入为需求文档并后台启动 Codex；
  4. 任务已全部完成 → 派生增量返修 Revision Task 并后台启动；
  5. 存在失败/暂停/待审任务 → 携带指示恢复并后台续跑。
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.database import db_manager
from app.executors import shared_app_server_executor
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.document_ingestor import ingest_requirement_text, list_project_tocs
from app.services.event_bus import event_bus
from app.services.merge_engine import review_task
from app.services.pipeline_coordinator import pipeline_coordinator
from app.services.run_logger import append_run_log, read_run_logs
from app.services.smart_approval import smart_approval_engine

router = APIRouter(prefix="/projects")

_AFFIRMATIVE_RE = re.compile(
    r"^(通过|确认|同意|可以|没问题|好|好的|行|ok|yes|approve|你来决定|交给你|直接完成|确认终验)[!！。.,，\s]*$",
    re.IGNORECASE,
)


class ProjectChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)


def _map_log_entry(run: AgentRun, task_map: dict[int, Task], idx: int, ln: dict[str, Any]) -> dict[str, Any] | None:
    kind = str(ln.get("kind") or "")
    details = ln.get("details") if isinstance(ln.get("details"), dict) else {}
    msg = str(ln.get("message") or "")
    ts = ln.get("ts")
    task = task_map.get(run.task_id or 0)
    base = {
        "id": f"run-{run.id}-{idx}",
        "run_id": run.id,
        "task_id": run.task_id,
        "task_key": task.task_key if task else "",
        "role": run.agent_role,
        "ts": ts,
    }
    if kind == "prompt.sent":
        extra = str(details.get("extra") or "").strip()
        return {**base, "type": "task_banner", "title": msg, "text": extra}
    if kind == "user.message":
        return {**base, "type": "user_message", "text": str(details.get("text") or msg)}
    if kind == "agent.message":
        return {**base, "type": "agent_message", "text": str(details.get("text") or msg)}
    if kind == "reasoning.completed":
        return {**base, "type": "reasoning", "text": str(details.get("text") or msg)}
    if kind in ("command.started", "command.completed"):
        item = details.get("item") if isinstance(details.get("item"), dict) else {}
        raw_cmd = item.get("command") or msg
        cmd_str = " ".join(str(x) for x in raw_cmd) if isinstance(raw_cmd, list) else str(raw_cmd)
        return {
            **base,
            "type": "command",
            "status": "running" if kind == "command.started" else "completed",
            "command": cmd_str,
            "exit_code": item.get("exitCode"),
            "output": str(item.get("aggregatedOutput") or item.get("output") or ""),
        }
    if kind == "file.changed":
        paths = details.get("paths") or []
        return {**base, "type": "file_change", "text": msg, "paths": paths}
    if kind in ("mcp.started", "mcp.completed"):
        return {**base, "type": "mcp_call", "status": "running" if kind == "mcp.started" else "completed", "text": msg}
    if kind in ("task.failed", "error"):
        return {**base, "type": "error", "text": msg}
    return None


@router.get("/{project_id}/conversation")
def get_project_conversation(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        runs = (
            db.query(AgentRun)
            .filter(AgentRun.project_id == project_id)
            .order_by(AgentRun.id.desc())
            .limit(15)
            .all()
        )
        runs.reverse()
        tasks = db.query(Task).filter(Task.project_id == project_id).all()
        task_map = {t.id: t for t in tasks}
        open_inbox = (
            db.query(ActionInboxItem)
            .filter(ActionInboxItem.project_id == project_id, ActionInboxItem.status == "open")
            .order_by(ActionInboxItem.id.asc())
            .all()
        )
        active_task = next((t for t in tasks if t.status == "running"), None)
        db.expunge_all()

    items: list[dict[str, Any]] = []
    for run in runs:
        _total, entries = read_run_logs(project_id, run.id, offset=0, limit=300)
        mapped_any = False
        for idx, ln in enumerate(entries):
            mapped = _map_log_entry(run, task_map, idx, ln)
            if mapped is not None:
                items.append(mapped)
                mapped_any = True
        if run.error_message and not any(it["run_id"] == run.id and it["type"] == "error" for it in items):
            items.append(
                {
                    "id": f"run-err-{run.id}",
                    "run_id": run.id,
                    "task_id": run.task_id,
                    "task_key": task_map[run.task_id].task_key if run.task_id in task_map else "",
                    "role": run.agent_role,
                    "type": "error",
                    "text": run.error_message,
                    "ts": run.finished_at.isoformat() if run.finished_at else None,
                }
            )
        elif not mapped_any and run.status == "running":
            t = task_map.get(run.task_id or 0)
            items.append(
                {
                    "id": f"run-start-{run.id}",
                    "run_id": run.id,
                    "task_id": run.task_id,
                    "task_key": t.task_key if t else "",
                    "role": run.agent_role,
                    "type": "task_banner",
                    "title": f"正在启动 {t.task_key if t else run.agent_role}…",
                    "text": "",
                    "ts": run.started_at.isoformat() if run.started_at else None,
                }
            )

    inbox_list = [
        {
            "id": it.id,
            "task_id": it.task_id,
            "item_type": it.item_type,
            "title": it.title,
            "payload": it.payload,
            "created_at": it.created_at.isoformat() if it.created_at else None,
        }
        for it in open_inbox
    ]

    return {
        "project_id": project_id,
        "is_running": pipeline_coordinator.is_project_running(project_id) or active_task is not None,
        "active_task": (
            {
                "id": active_task.id,
                "task_key": active_task.task_key,
                "title": active_task.title,
                "role": active_task.role,
                "phase": active_task.phase,
            }
            if active_task
            else None
        ),
        "items": items[-200:],
        "open_inbox": inbox_list,
    }


@router.post("/{project_id}/chat")
async def send_project_chat(project_id: int, payload: ProjectChatRequest) -> dict[str, Any]:
    msg = payload.message.strip()
    if not msg:
        raise HTTPException(status_code=422, detail="消息不能为空")

    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        open_clar = (
            db.query(ActionInboxItem)
            .filter(
                ActionInboxItem.project_id == project_id,
                ActionInboxItem.status == "open",
                ActionInboxItem.item_type == "clarification",
            )
            .order_by(ActionInboxItem.id.asc())
            .first()
        )
        last_run = (
            db.query(AgentRun)
            .filter(AgentRun.project_id == project_id)
            .order_by(AgentRun.id.desc())
            .first()
        )
        tasks = db.query(Task).filter(Task.project_id == project_id).order_by(Task.id.asc()).all()
        db.expunge_all()

    if last_run is not None:
        append_run_log(project_id, last_run.id, "info", "user.message", msg[:200], {"text": msg})
    event_bus.publish_ephemeral("codex.user.message", msg[:200], project_id=project_id, actor="human", details={"text": msg})

    # 1. 有待回答提问 → 直接答复并唤醒
    if open_clar is not None:
        with db_manager.session() as db:
            row = db.get(ActionInboxItem, open_clar.id)
            if row is not None and row.status == "open":
                row.status = "resolved"
                row.resolution = {"decision": "answered", "note": msg}
                db.commit()
        woke = smart_approval_engine.resolve(
            open_clar.id,
            "answered",
            note=msg,
            questions=list((open_clar.payload or {}).get("questions") or []),
        )
        if not woke:
            if open_clar.task_id:
                pipeline_coordinator.queue_steer(open_clar.task_id, msg)
            pipeline_coordinator.start_background(project_id)
        return {"mode": "answered_clarification", "inbox_item_id": open_clar.id, "woke_live": woke}

    # 2. 有运行中 Codex Turn → 实时 turn/steer 插话纠偏
    if await shared_app_server_executor.steer_project(project_id, msg):
        return {"mode": "steered_live", "ok": True}

    # 3. 存在 awaiting_review 任务：肯定回复直接通过并合并封板；具体意见则清理旧终验待办并返修
    review_target = next((t for t in tasks if t.status == "awaiting_review"), None)
    if review_target is not None and _AFFIRMATIVE_RE.match(msg):
        with db_manager.session() as db:
            db.query(ActionInboxItem).filter(
                ActionInboxItem.project_id == project_id,
                ActionInboxItem.task_id == review_target.id,
                ActionInboxItem.status == "open",
                ActionInboxItem.item_type.in_(("final_acceptance", "scope_conflict", "clarification")),
            ).update({"status": "resolved", "resolution": {"decision": "approve", "note": msg}})
            db.commit()
        merged = review_task(review_target.id, "approve_expand_scope", msg)
        await pipeline_coordinator._try_seal_phase(project_id, review_target.phase)
        pipeline_coordinator._sync_current_phase(project_id)
        return {"mode": "approved_and_merged", "task_id": review_target.id, "merged": merged.get("merged", False)}

    # 4. 尚无需求与任务 → 自动作为需求摄入并启动 Codex 自主交付
    has_tocs = len(list_project_tocs(project_id)) > 0
    if not has_tocs and not tasks:
        ingest_requirement_text(proj, msg, "requirement.md")
        pipeline_coordinator.start_background(project_id)
        return {"mode": "ingested_and_started", "ok": True}

    # 4.5 全部任务已完成 → 自动派生增量返修 Revision Task 并后台执行
    if tasks and all(t.status == "completed" for t in tasks):
        rev = pipeline_coordinator.create_revision_task(project_id, msg)
        pipeline_coordinator.start_background(project_id)
        return {"mode": "revision_started", "revision": rev}

    # 5. 恢复失败/暂停/待审任务并携带指示继续（清理旧阻塞待办防重复堆积）
    target = review_target or next((t for t in tasks if t.status in ("failed", "paused", "blocked_quota")), None)
    if target is None:
        target = next((t for t in tasks if t.status in ("ready", "pending")), None)
    if target is not None:
        pipeline_coordinator.queue_steer(target.id, msg)
        with db_manager.session() as db:
            t_row = db.get(Task, target.id)
            if t_row is not None and t_row.status in ("failed", "paused", "awaiting_review", "blocked_quota"):
                t_row.status = "ready"
                t_row.wake_at = None
                db.query(ActionInboxItem).filter(
                    ActionInboxItem.project_id == project_id,
                    ActionInboxItem.task_id == target.id,
                    ActionInboxItem.status == "open",
                    ActionInboxItem.item_type.in_(("circuit_breaker", "scope_conflict", "final_acceptance")),
                ).update({"status": "resolved", "resolution": {"decision": "rework", "note": msg}})
                db.commit()
    pipeline_coordinator.start_background(project_id)
    return {"mode": "resumed_with_instruction", "task_id": target.id if target else None}
