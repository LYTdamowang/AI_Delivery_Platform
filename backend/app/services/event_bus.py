"""零轮询内存广播 EventBus（SQLite 短事务落库 + asyncio.Queue 直推 SSE，P-19）。

设计要点：
- publish() 使用独立短事务写入 SQLite 后立即 commit 并释放连接，绝不持锁 await。
- 内存订阅者按 project_id 过滤（None 表示全局收件箱订阅）。
- shutdown() 向所有活跃队列推送 None 哨兵，保障 uvicorn --reload 0.2s 内干净退出。
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, AsyncGenerator

from app.core.database import db_manager
from app.models import Event
from app.schemas.event import EventRead


@dataclass
class _Subscriber:
    project_id: int | None
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[EventRead | None]


class EventBus:
    """进程内 SQLite + asyncio.Queue 双通道事件总线。"""

    def __init__(self, max_queue_size: int = 512) -> None:
        self._max_queue_size = max_queue_size
        self._lock = threading.Lock()
        self._subscribers: set[int] = set()
        self._registry: dict[int, _Subscriber] = {}
        self._next_sub_id = 1
        self._next_ephemeral_id = -1
        self._shutting_down = False

    @property
    def shutting_down(self) -> bool:
        return self._shutting_down

    def reset(self) -> None:
        """服务启动或测试重置时清除停机标记。"""
        with self._lock:
            self._shutting_down = False

    def shutdown(self) -> None:
        """通知所有活跃 SSE 订阅队列立即退出，防止热重载卡死（P-19）。"""
        with self._lock:
            self._shutting_down = True
            subs = list(self._registry.values())
        for sub in subs:
            try:
                sub.loop.call_soon_threadsafe(self._push_sentinel, sub.queue)
            except RuntimeError:
                pass

    @staticmethod
    def _push_sentinel(queue: asyncio.Queue[EventRead | None]) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(None)
        except asyncio.QueueFull:
            pass

    @staticmethod
    def _push_event(queue: asyncio.Queue[EventRead | None], event: EventRead) -> None:
        if queue.full():
            # 丢弃最旧事件保最新，避免慢客户端拖垮总线
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def _broadcast(self, event: EventRead) -> None:
        with self._lock:
            subs = [
                sub
                for sub in self._registry.values()
                if sub.project_id is None or sub.project_id == event.project_id
            ]
        for sub in subs:
            try:
                sub.loop.call_soon_threadsafe(self._push_event, sub.queue, event)
            except RuntimeError:
                pass

    def publish(
        self,
        event_type: str,
        summary: str,
        *,
        project_id: int | None = None,
        task_id: int | None = None,
        agent_run_id: int | None = None,
        severity: str = "info",
        actor: str = "platform",
        why_reason: str = "",
        next_action: str = "",
        details: dict[str, Any] | None = None,
    ) -> EventRead:
        """短事务落库四要素事件，随后无阻塞广播给内存订阅者。"""
        with db_manager.session() as db:
            row = Event(
                project_id=project_id,
                task_id=task_id,
                agent_run_id=agent_run_id,
                event_type=event_type,
                severity=severity,
                actor=actor,
                summary=summary,
                why_reason=why_reason,
                next_action=next_action,
                details=dict(details or {}),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            event = EventRead.model_validate(row)
        self._broadcast(event)
        return event

    def publish_ephemeral(
        self,
        event_type: str,
        summary: str,
        *,
        project_id: int | None = None,
        task_id: int | None = None,
        agent_run_id: int | None = None,
        severity: str = "info",
        actor: str = "codex",
        details: dict[str, Any] | None = None,
    ) -> EventRead:
        """仅内存直推高频流式增量（零 SQLite 写入，负 ID 区分持久化事件）。"""
        with self._lock:
            eid = self._next_ephemeral_id
            self._next_ephemeral_id -= 1
        event = EventRead(
            id=eid,
            project_id=project_id,
            task_id=task_id,
            agent_run_id=agent_run_id,
            event_type=event_type,
            severity=severity,
            actor=actor,
            summary=summary,
            why_reason="",
            next_action="",
            details=dict(details or {}),
            created_at=datetime.now(UTC),
        )
        self._broadcast(event)
        return event

    def fetch_since(
        self,
        after_id: int = 0,
        *,
        project_id: int | None = None,
        limit: int = 200,
    ) -> list[EventRead]:
        """单次短查询补齐 id > after_id 的历史增量（用于 Last-Event-ID 重连）。"""
        safe_limit = max(1, min(limit, 1000))
        with db_manager.session() as db:
            query = db.query(Event).filter(Event.id > after_id)
            if project_id is not None:
                query = query.filter(Event.project_id == project_id)
            rows = query.order_by(Event.id.asc()).limit(safe_limit).all()
            return [EventRead.model_validate(r) for r in rows]

    @asynccontextmanager
    async def subscribe(
        self, project_id: int | None = None
    ) -> AsyncGenerator[asyncio.Queue[EventRead | None], None]:
        """订阅实时事件流；退出上下文自动注销，零内存泄漏。"""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[EventRead | None] = asyncio.Queue(maxsize=self._max_queue_size)
        with self._lock:
            sub_id = self._next_sub_id
            self._next_sub_id += 1
            self._registry[sub_id] = _Subscriber(
                project_id=project_id,
                loop=loop,
                queue=queue,
            )
            self._subscribers.add(sub_id)
            already_stopping = self._shutting_down
        if already_stopping:
            queue.put_nowait(None)
        try:
            yield queue
        finally:
            with self._lock:
                self._registry.pop(sub_id, None)
                self._subscribers.discard(sub_id)


event_bus = EventBus()
