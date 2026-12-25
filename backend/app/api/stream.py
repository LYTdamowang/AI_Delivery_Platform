"""SSE 实时事件流与历史事件查询 API（零轮询内存直推，Last-Event-ID 断线补齐，P-19）。"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas.event import EventRead
from app.services.event_bus import event_bus

router = APIRouter()

_KEEPALIVE_SECONDS = 15.0


def _format_sse(event: EventRead) -> str:
    payload = event.model_dump(mode="json")
    return f"id: {event.id}\nevent: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/events", response_model=list[EventRead])
def list_events(
    project_id: int | None = Query(default=None),
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[EventRead]:
    """查询历史事件列表（按 ID 升序）。"""
    return event_bus.fetch_since(after_id, project_id=project_id, limit=limit)


@router.get("/stream/events")
async def stream_events(
    request: Request,
    project_id: int | None = Query(default=None),
    after_id: int = Query(default=0, ge=0),
    once: bool = Query(default=False),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """SSE 实时流：先订阅内存队列再执行一次 DB 增量补齐，去重保证零漏事件且零轮询。"""
    cursor = after_id
    if last_event_id and last_event_id.strip().isdigit():
        cursor = max(cursor, int(last_event_id.strip()))

    async def _generator():
        last_sent_id = cursor
        try:
            async with event_bus.subscribe(project_id=project_id) as queue:
                # 1. 短查询补齐断线期间缺失的历史事件
                backlog = await asyncio.to_thread(
                    event_bus.fetch_since, last_sent_id, project_id=project_id, limit=500
                )
                for ev in backlog:
                    if ev.id > last_sent_id:
                        last_sent_id = ev.id
                        yield _format_sse(ev)

                if once:
                    return

                # 2. 纯内存队列实时推送，零 DB 轮询
                while not event_bus.shutting_down:
                    if await request.is_disconnected():
                        return
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=_KEEPALIVE_SECONDS)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if item is None:
                        # 停机哨兵：立即干净退出（P-19）
                        return
                    if item.id > last_sent_id:
                        last_sent_id = item.id
                        yield _format_sse(item)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
