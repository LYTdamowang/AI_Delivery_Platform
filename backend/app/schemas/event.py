"""四要素透明可视化事件模型（docs/04-api-and-mcp-contract.md）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EventCreate(BaseModel):
    """发布事件入参。"""

    event_type: str
    summary: str
    project_id: int | None = None
    task_id: int | None = None
    agent_run_id: int | None = None
    severity: str = "info"  # debug | info | warning | error | critical
    actor: str = "platform"
    why_reason: str = ""
    next_action: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


class EventRead(BaseModel):
    """事件读出模型。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int | None = None
    task_id: int | None = None
    agent_run_id: int | None = None
    event_type: str
    severity: str
    actor: str
    summary: str
    why_reason: str
    next_action: str
    details: dict[str, Any]
    created_at: datetime
