"""M0 测试：零轮询 EventBus 内存广播、Last-Event-ID 增量补齐与优雅停机退出（P-19）。"""

from __future__ import annotations

import asyncio
import json
import time

from starlette.requests import Request

from app.api.stream import stream_events
from app.services.event_bus import event_bus


def _make_dummy_request() -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/stream/events",
        "headers": [],
        "query_string": b"",
    }

    async def _receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(scope, _receive)


async def test_event_bus_broadcast_and_last_event_id_catchup(isolated_env):
    """验证发布四要素事件即时广播，且 Last-Event-ID 精确补齐不重复。"""
    e1 = event_bus.publish(
        "test.first",
        "第一条事件",
        actor="unit-test",
        why_reason="验证落库",
        next_action="继续发布",
    )
    e2 = event_bus.publish(
        "test.second",
        "第二条事件",
        actor="unit-test",
        why_reason="验证增量",
        next_action="校验订阅",
    )

    caught = event_bus.fetch_since(e1.id)
    assert [e.id for e in caught] == [e2.id]

    async with event_bus.subscribe() as queue:
        e3 = event_bus.publish("test.live", "实时直推事件", actor="unit-test")
        received = await asyncio.wait_for(queue.get(), timeout=1.0)
        assert received is not None
        assert received.id == e3.id
        assert received.summary == "实时直推事件"
        assert received.actor == "unit-test"


async def test_sse_stream_once_supports_last_event_id(isolated_env):
    """验证 SSE stream_events 按 Last-Event-ID 严格升序输出。"""
    e1 = event_bus.publish("sse.a", "事件 A")
    e2 = event_bus.publish("sse.b", "事件 B")

    resp = await stream_events(
        request=_make_dummy_request(),
        project_id=None,
        after_id=0,
        once=True,
        last_event_id=str(e1.id),
    )
    chunks: list[str] = []
    async for chunk in resp.body_iterator:
        chunks.append(chunk if isinstance(chunk, str) else chunk.decode("utf-8"))
    raw = "".join(chunks)
    assert f"id: {e2.id}" in raw
    assert f"id: {e1.id}" not in raw
    data_line = [ln for ln in raw.splitlines() if ln.startswith("data: ")][0]
    parsed = json.loads(data_line[6:])
    assert parsed["event_type"] == "sse.b"


async def test_sse_stream_exits_quickly_on_shutdown_sentinel(isolated_env):
    """P-19：调用 event_bus.shutdown() 后活跃 SSE 流应在 0.5s 内干净退出。"""
    resp = await stream_events(
        request=_make_dummy_request(),
        project_id=None,
        after_id=0,
        once=False,
        last_event_id=None,
    )

    async def _consume():
        async for _ in resp.body_iterator:
            pass

    consumer = asyncio.create_task(_consume())
    await asyncio.sleep(0.05)
    t0 = time.monotonic()
    event_bus.shutdown()
    await asyncio.wait_for(consumer, timeout=0.5)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.5
