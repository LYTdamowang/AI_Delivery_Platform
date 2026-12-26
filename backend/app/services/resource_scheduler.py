"""跨项目全局并发调度器、QUOTA_HIT 限流唤醒与崩溃重启对账（M4-T3/T4 / P-18 / P-19）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.codex_settings import load_codex_settings
from app.services.event_bus import event_bus
from app.services.worktree_guard import WorktreeCorruptedError, worktree_guard


def mark_task_quota_blocked(task_id: int, *, resets_at: datetime | None = None, backoff_seconds: int | None = None) -> dict[str, Any]:
    """QUOTA_HIT 无损休眠：保留 Worktree 代码，retry_count 不增加，写入 wake_at（P-18）。"""
    if backoff_seconds is None:
        from app.services.codex_settings import resolve_effective_channel
        backoff_seconds = 60 if resolve_effective_channel()["is_third_party"] else 300
    wake_dt = resets_at or (datetime.now(UTC) + timedelta(seconds=backoff_seconds))
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise LookupError(f"任务不存在: {task_id}")
        task.status = "blocked_quota"
        task.wake_at = wake_dt
        pid, key, retries, wt = task.project_id, task.task_key, task.retry_count, task.worktree_rel_path
        db.commit()

    event_bus.publish(
        "quota.hit",
        f"任务 {key} 触发额度限流，已保留 Worktree 并排期 {wake_dt.isoformat()} 自动唤醒（P-18）",
        project_id=pid,
        task_id=task_id,
        severity="warning",
        actor="GlobalResourceScheduler",
        why_reason="收到 QUOTA_HIT / 429 限流信号（不扣重试次数）",
        next_action="到期由后台调度器自动恢复为 ready 续跑",
        details={"wake_at": wake_dt.isoformat(), "retry_count": retries, "worktree_rel_path": wt},
    )
    return {"task_id": task_id, "status": "blocked_quota", "retry_count": retries, "wake_at": wake_dt.isoformat()}


def wake_due_quota_tasks(now: datetime | None = None) -> list[int]:
    """扫描已到达 wake_at 的 blocked_quota 任务并自动切回 ready。"""
    current = now or datetime.now(UTC)
    woken: list[int] = []
    with db_manager.session() as db:
        rows = db.query(Task).filter(Task.status == "blocked_quota").all()
        for t in rows:
            if t.wake_at is None:
                continue
            w = t.wake_at if t.wake_at.tzinfo is not None else t.wake_at.replace(tzinfo=UTC)
            if w <= current:
                t.status = "ready"
                t.wake_at = None
                woken.append(t.id)
        if woken:
            db.commit()
    for tid in woken:
        event_bus.publish(
            "quota.woken",
            f"任务 #{tid} 额度冷却期结束，已自动唤醒为 ready 续跑",
            task_id=tid,
            actor="GlobalResourceScheduler",
            why_reason="已到达 wake_at 唤醒时间",
            next_action="重新进入跨项目并发调度队列",
        )
    return woken


def reconcile_on_startup() -> dict[str, Any]:
    """服务启动崩溃对账恢复（P-19）：安全重置残留 running 任务并保留 open 收件箱待办。"""
    recovered_tasks: list[int] = []
    quarantined_tasks: list[int] = []
    with db_manager.session() as db:
        stale_runs = db.query(AgentRun).filter(AgentRun.status == "running").all()
        for r in stale_runs:
            r.status = "interrupted"
            r.finished_at = datetime.now(UTC)
            r.error_message = "平台重启对账：上一次进程异常中断"

        stale_tasks = db.query(Task).filter(Task.status.in_(("running", "verifying", "merging"))).all()
        for t in stale_tasks:
            proj = db.get(Project, t.project_id)
            if t.worktree_rel_path and proj is not None:
                wt_p = (storage_manager.data_root / t.worktree_rel_path).resolve()
                repo_p = (storage_manager.data_root / proj.repo_rel_path).resolve()
                if wt_p.exists():
                    try:
                        worktree_guard.verify_worktree(wt_p, repo_p, quarantine=True)
                    except WorktreeCorruptedError:
                        t.status = "failed"
                        quarantined_tasks.append(t.id)
                        continue
            t.status = "ready"
            recovered_tasks.append(t.id)

        open_inbox_count = db.query(ActionInboxItem).filter(ActionInboxItem.status == "open").count()
        db.commit()

    if recovered_tasks or quarantined_tasks:
        event_bus.publish(
            "system.reconciled",
            f"启动崩溃对账完成：恢复 {len(recovered_tasks)} 个任务，隔离 {len(quarantined_tasks)} 个损坏现场（保留 {open_inbox_count} 条待办）",
            actor="GlobalResourceScheduler",
            why_reason="服务重启一致性检查（P-19）",
            next_action="恢复任务已重置为 ready，持久化 Action Inbox 原样保留",
            details={"recovered": recovered_tasks, "quarantined": quarantined_tasks, "open_inbox": open_inbox_count},
        )
    return {
        "recovered_tasks": recovered_tasks,
        "quarantined_tasks": quarantined_tasks,
        "open_inbox_count": open_inbox_count,
    }


def select_global_dispatch_queue(limit: int | None = None) -> list[dict[str, Any]]:
    """跨项目优先级 + 交付期排序挑选可执行任务（遵守全局 max_concurrency 信号量）。"""
    max_conc = limit if limit is not None else int(load_codex_settings().get("max_concurrency", 2))
    with db_manager.session() as db:
        running_count = db.query(Task).filter(Task.status == "running").count()
        slots = max(0, max_conc - running_count)
        if slots == 0:
            return []
        rows = (
            db.query(Task, Project)
            .join(Project, Task.project_id == Project.id)
            .filter(Task.status == "ready", Project.lifecycle_status == "active")
            .all()
        )
        ranked = sorted(
            rows,
            key=lambda pair: (
                -(pair[1].priority or 0),
                pair[1].due_date.isoformat() if pair[1].due_date else "9999-12-31",
                -(pair[0].priority or 0),
                pair[0].id,
            ),
        )
        return [
            {
                "task_id": t.id,
                "task_key": t.task_key,
                "project_id": p.id,
                "project_name": p.name,
                "project_priority": p.priority,
            }
            for t, p in ranked[:slots]
        ]


class GlobalResourceScheduler:
    """后台定时唤醒限流任务的轻量化常驻调度器。"""

    def __init__(self) -> None:
        self._wake_task: asyncio.Task[Any] | None = None

    def start(self) -> None:
        if self._wake_task and not self._wake_task.done():
            return
        self._wake_task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        try:
            while True:
                wake_due_quota_tasks()
                await asyncio.sleep(30.0)
        except asyncio.CancelledError:
            return

    def stop(self) -> None:
        if self._wake_task and not self._wake_task.done():
            self._wake_task.cancel()
            self._wake_task = None


resource_scheduler = GlobalResourceScheduler()
