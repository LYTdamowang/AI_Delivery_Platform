"""任务 DAG 查询、双栏 Diff 评审、精细控制与实时插话纠偏 API（M2-T2 / M2-T4）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.database import db_manager
from app.models import Project, Task
from app.services.dag_scheduler import build_dag_payload
from app.services.event_bus import event_bus
from app.services.merge_engine import inspect_task_diff, review_task
from app.services.pipeline_coordinator import pipeline_coordinator
from app.services.worktree_guard import WorktreeCorruptedError, WorktreeError

router = APIRouter()


class SteerRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=2000)


class TaskReviewRequest(BaseModel):
    action: str = Field(..., description="approve | approve_expand_scope | discard_extra | reject")
    note: str = ""


@router.get("/projects/{project_id}/tasks")
def get_project_tasks(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    return build_dag_payload(project_id)


@router.get("/tasks/{task_id}/diff")
def get_task_diff(task_id: int) -> dict[str, Any]:
    try:
        return inspect_task_diff(task_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorktreeCorruptedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/review")
async def submit_task_review(task_id: int, payload: TaskReviewRequest) -> dict[str, Any]:
    try:
        res = review_task(task_id, payload.action, payload.note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except WorktreeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    with db_manager.session() as db:
        t = db.get(Task, task_id)
        pid = t.project_id if t else None
    if pid is not None and payload.action in ("approve", "approve_expand_scope", "discard_extra", "reject"):
        res["auto_resumed"] = pipeline_coordinator.resume_if_auto_pilot(pid)
    return res


@router.post("/tasks/{task_id}/steer")
def steer_task(task_id: int, payload: SteerRequest) -> dict[str, Any]:
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        pid, key = task.project_id, task.task_key
    queued = pipeline_coordinator.queue_steer(task_id, payload.instruction)
    event_bus.publish(
        "task.steered",
        f"已向任务 {key} 注入实时插话纠偏指令",
        project_id=pid,
        task_id=task_id,
        actor="human",
        why_reason=payload.instruction[:200],
        next_action="将在当前/下一执行回合自动注入上下文",
    )
    return {"task_id": task_id, "queued_count": len(queued)}


@router.post("/tasks/{task_id}/pause")
def pause_task(task_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if task.status == "completed":
            raise HTTPException(status_code=409, detail="已完成任务不可暂停")
        task.status = "paused"
        pid, key = task.project_id, task.task_key
        db.commit()
    event_bus.publish("task.paused", f"已暂停任务 {key}", project_id=pid, task_id=task_id, actor="human")
    return {"task_id": task_id, "status": "paused"}


@router.post("/tasks/{task_id}/resume")
def resume_task(task_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if task.status == "completed":
            raise HTTPException(status_code=409, detail="已完成任务不可恢复")
        task.status = "ready"
        task.wake_at = None
        pid, key = task.project_id, task.task_key
        db.commit()
    event_bus.publish("task.resumed", f"已恢复任务 {key} 为就绪态", project_id=pid, task_id=task_id, actor="human")
    return {"task_id": task_id, "status": "ready"}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if task.status == "completed":
            raise HTTPException(status_code=409, detail="已完成任务不可取消")
        task.status = "failed"
        pid, key = task.project_id, task.task_key
        db.commit()
    event_bus.publish("task.cancelled", f"已取消任务 {key}", project_id=pid, task_id=task_id, actor="human")
    return {"task_id": task_id, "status": "failed"}
