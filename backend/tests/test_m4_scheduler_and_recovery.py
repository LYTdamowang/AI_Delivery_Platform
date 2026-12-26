"""M4 测试：多项目并发调度队列、QUOTA_HIT 保现场定时唤醒（P-18）与崩溃重启对账（P-19）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.resource_scheduler import (
    mark_task_quota_blocked,
    reconcile_on_startup,
    select_global_dispatch_queue,
    wake_due_quota_tasks,
)
from app.services.worktree_guard import worktree_guard


def test_global_concurrency_queue_priority_ordering(isolated_env):
    """3 个异构项目按 priority 降序 + 并发信号量限流公平派发。"""
    with db_manager.session() as db:
        p_low = Project(name="Low", slug="low", repo_rel_path="r1", priority=1)
        p_high = Project(name="High", slug="high", repo_rel_path="r2", priority=10)
        p_mid = Project(name="Mid", slug="mid", repo_rel_path="r3", priority=5)
        db.add_all([p_low, p_high, p_mid])
        db.flush()
        db.add_all(
            [
                Task(project_id=p_low.id, task_key="tl", phase="implementation", title="LowT", status="ready"),
                Task(project_id=p_high.id, task_key="th", phase="implementation", title="HighT", status="ready"),
                Task(project_id=p_mid.id, task_key="tm", phase="implementation", title="MidT", status="ready"),
            ]
        )
        db.commit()

    picked = select_global_dispatch_queue(limit=2)
    assert [x["project_name"] for x in picked] == ["High", "Mid"]


def test_quota_hit_preserves_worktree_and_wakes_on_timer(isolated_env):
    """P-18：QUOTA_HIT 保留 Worktree、retry_count=0，到达 wake_at 自动唤醒回 ready。"""
    with db_manager.session() as db:
        proj = Project(name="QuotaProj", slug="quota-proj", repo_rel_path="pending")
        db.add(proj)
        db.flush()
        repo = worktree_guard.init_project_repo(proj.id, proj.slug)
        proj.repo_rel_path = to_posix_rel(repo, storage_manager.data_root)
        task = Task(project_id=proj.id, task_key="tq", phase="implementation", title="Q", status="running", retry_count=0)
        db.add(task)
        db.commit()
        pid, tid = proj.id, task.id

    wt, br = worktree_guard.create_worktree(pid, tid, repo)
    (wt / "src" / "wip.py").write_text("wip = 1\n", encoding="utf-8")
    with db_manager.session() as db:
        row = db.get(Task, tid)
        row.worktree_rel_path, row.branch_name = to_posix_rel(wt, storage_manager.data_root), br
        db.commit()

    past_wake = datetime.now(UTC) - timedelta(seconds=5)
    info = mark_task_quota_blocked(tid, resets_at=past_wake)
    assert info["status"] == "blocked_quota"
    assert info["retry_count"] == 0
    assert (wt / "src" / "wip.py").is_file()

    woken = wake_due_quota_tasks()
    assert tid in woken
    with db_manager.session() as db:
        t = db.get(Task, tid)
        assert t.status == "ready"
        assert t.retry_count == 0


def test_startup_reconciliation_recovers_tasks_and_keeps_inbox(isolated_env):
    """P-19：崩溃重启后残留 running 任务重置 ready，持久化 ActionInboxItem 不丢失。"""
    with db_manager.session() as db:
        proj = Project(name="CrashProj", slug="crash-proj", repo_rel_path="pending")
        db.add(proj)
        db.flush()
        repo = worktree_guard.init_project_repo(proj.id, proj.slug)
        proj.repo_rel_path = to_posix_rel(repo, storage_manager.data_root)
        task = Task(project_id=proj.id, task_key="tc", phase="implementation", title="C", status="running")
        db.add(task)
        db.flush()
        run = AgentRun(project_id=proj.id, task_id=task.id, agent_role="developer", status="running")
        inbox = ActionInboxItem(project_id=proj.id, task_id=task.id, item_type="approval", status="open", title="保留待办", payload={})
        db.add_all([run, inbox])
        db.commit()
        tid, rid, iid = task.id, run.id, inbox.id

    rec = reconcile_on_startup()
    assert tid in rec["recovered_tasks"]
    assert rec["open_inbox_count"] >= 1
    with db_manager.session() as db:
        assert db.get(Task, tid).status == "ready"
        assert db.get(AgentRun, rid).status == "interrupted"
        assert db.get(ActionInboxItem, iid).status == "open"
