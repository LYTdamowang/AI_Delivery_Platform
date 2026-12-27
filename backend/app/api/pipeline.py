"""单脑 6 阶段流水线编排与终验增量返修 API（M2-T1 / P-13）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.database import db_manager
from app.models import ActionInboxItem, Project, Task
from app.services.event_bus import event_bus
from app.services.pipeline_coordinator import pipeline_coordinator

router = APIRouter(prefix="/projects")


class PipelineStartRequest(BaseModel):
    executor_kind: str | None = None
    max_steps: int = Field(default=20, ge=1, le=50)


class RevisionCreateRequest(BaseModel):
    feedback: str = Field(..., min_length=1, max_length=2000)
    parent_task_key: str | None = None
    auto_run: bool = False
    executor_kind: str | None = None


@router.post("/{project_id}/pipeline/start")
async def start_pipeline(
    project_id: int,
    payload: PipelineStartRequest | None = None,
    run_until_idle: bool = Query(default=False),
) -> dict[str, Any]:
    """启动或恢复项目流水线（run_until_idle=true 支持确定性同步推进至挂起/完成）。"""
    body = payload or PipelineStartRequest()
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    if run_until_idle:
        return await pipeline_coordinator.run_until_idle(
            project_id, executor_kind=body.executor_kind, max_steps=body.max_steps
        )
    pipeline_coordinator.start_background(project_id, executor_kind=body.executor_kind)
    return {"project_id": project_id, "started": True, "mode": "background"}


@router.post("/{project_id}/pipeline/pause")
def pause_pipeline(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise HTTPException(status_code=404, detail="项目不存在")
    return pipeline_coordinator.pause_project(project_id)


@router.post("/{project_id}/pipeline/recover")
async def recover_pipeline(project_id: int, auto_start: bool = Query(default=False)) -> dict[str, Any]:
    """对账并恢复因异常中断或挂起失败的任务（不回退已 completed 任务）。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        recovered: list[int] = []
        rows = (
            db.query(Task)
            .filter(Task.project_id == project_id, Task.status.in_(("failed", "paused", "blocked_quota")))
            .all()
        )
        for t in rows:
            t.status = "ready"
            t.wake_at = None
            recovered.append(t.id)
        # 同步清理已失效的阻塞熔断待办
        open_breakers = (
            db.query(ActionInboxItem)
            .filter(
                ActionInboxItem.project_id == project_id,
                ActionInboxItem.status == "open",
                ActionInboxItem.item_type == "circuit_breaker",
            )
            .all()
        )
        for it in open_breakers:
            it.status = "resolved"
            it.resolution = {"decision": "recovered"}
        proj.lifecycle_status = "active"
        db.commit()

    event_bus.publish(
        "pipeline.recovered",
        f"项目 #{project_id} 已恢复 {len(recovered)} 个中断/失败任务",
        project_id=project_id,
        actor="PipelineCoordinator",
        why_reason="人工触发故障对账恢复",
        next_action="重新启动流水线即可继续执行",
        details={"recovered_task_ids": recovered},
    )
    started = False
    if auto_start:
        pipeline_coordinator.start_background(project_id)
        started = True
    return {"project_id": project_id, "recovered_task_ids": recovered, "started": started}


@router.post("/{project_id}/revisions", status_code=201)
async def create_revision(project_id: int, payload: RevisionCreateRequest) -> dict[str, Any]:
    """终验阶段提交一句话增量返修意见，派生带 parent_revision_of 的新任务（P-13）。"""
    try:
        data = pipeline_coordinator.create_revision_task(
            project_id, payload.feedback, parent_task_key=payload.parent_task_key
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if payload.auto_run:
        run_res = await pipeline_coordinator.execute_single_task(
            data["id"], executor_kind=payload.executor_kind
        )
        data["execution"] = run_res
    return data
