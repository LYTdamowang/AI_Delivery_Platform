"""全局持久化待办收件箱（Action Inbox）API（FR-01 / FR-05 / AC-01-2）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.database import db_manager
from app.models import ActionInboxItem
from app.services.event_bus import event_bus
from app.services.smart_approval import smart_approval_engine

router = APIRouter(prefix="/inbox")


class InboxResolveRequest(BaseModel):
    decision: str = "resolved"  # accept | decline | approve | reject | answered
    answers: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


def _serialize(item: ActionInboxItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "project_id": item.project_id,
        "task_id": item.task_id,
        "agent_run_id": item.agent_run_id,
        "item_type": item.item_type,
        "status": item.status,
        "title": item.title,
        "payload": item.payload,
        "resolution": item.resolution,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
    }


@router.get("")
def list_inbox_items(
    status: str = Query(default="open"),
    item_type: str | None = Query(default=None),
    project_id: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    with db_manager.session() as db:
        query = db.query(ActionInboxItem)
        if status and status != "all":
            query = query.filter(ActionInboxItem.status == status)
        if item_type:
            query = query.filter(ActionInboxItem.item_type == item_type)
        if project_id is not None:
            query = query.filter(ActionInboxItem.project_id == project_id)
        rows = query.order_by(ActionInboxItem.id.desc()).all()
        return [_serialize(r) for r in rows]


@router.post("/{item_id}/resolve")
def resolve_inbox_item(item_id: int, payload: InboxResolveRequest) -> dict[str, Any]:
    with db_manager.session() as db:
        item = db.get(ActionInboxItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="待办项不存在")
        if item.status != "open":
            raise HTTPException(status_code=409, detail=f"待办项已处于 {item.status} 状态")
        item.status = "resolved"
        item.resolution = payload.model_dump()
        item.resolved_at = datetime.now(UTC)
        db.commit()
        db.refresh(item)
        serialized = _serialize(item)

    resumed_live = False
    review_result: dict[str, Any] | None = None
    item_type = serialized["item_type"]
    if item_type in ("approval", "clarification"):
        questions = list((serialized.get("payload") or {}).get("questions") or [])
        resumed_live = smart_approval_engine.resolve(
            item_id,
            payload.decision,
            answers=payload.answers or None,
            note=payload.note,
            questions=questions or None,
        )
    elif item_type in ("scope_conflict", "final_acceptance") and serialized["task_id"]:
        from app.services.merge_engine import review_task
        if payload.decision in ("approve", "approve_expand_scope", "discard_extra", "reject"):
            review_result = review_task(serialized["task_id"], payload.decision, payload.note)

    auto_resumed = False
    if not resumed_live and payload.decision not in ("decline",):
        from app.services.pipeline_coordinator import pipeline_coordinator
        auto_resumed = pipeline_coordinator.resume_if_auto_pilot(serialized["project_id"])

    event_bus.publish(
        "inbox.resolved",
        f"已处理待办 #{item_id}：{serialized['title']}（{payload.decision}）",
        project_id=serialized["project_id"],
        task_id=serialized["task_id"],
        agent_run_id=serialized["agent_run_id"],
        actor="human",
        why_reason=payload.note or f"用户决议：{payload.decision}",
        next_action="已唤醒原 Codex 回合继续执行" if resumed_live else "记录决议供流水线后续步骤读取",
        details={"inbox_item_id": item_id, "decision": payload.decision, "resumed_live": resumed_live},
    )
    out = {**serialized, "resumed_live": resumed_live, "auto_resumed": auto_resumed}
    if review_result is not None:
        out["review_result"] = review_result
    return out
