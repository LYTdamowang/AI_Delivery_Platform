"""M2 测试：DAG 环检测、并行重叠串行化、Scope 自动愈合（P-11）、合并冲突保现场（P-12）与打回 Tree Hash 校验（P-14）。"""

from __future__ import annotations

import pytest

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.dag_scheduler import (
    DagValidationError,
    select_non_overlapping_batch,
    validate_tasks_spec,
)
from app.services.merge_engine import (
    check_rework_substance,
    evaluate_scope_and_heal,
    inspect_task_diff,
    merge_task_worktree,
    review_task,
)
from app.services.worktree_guard import worktree_guard


def _make_project(name: str = "M2 Merge") -> tuple[Project, object]:
    with db_manager.session() as db:
        proj = Project(name=name, slug="m2-merge", repo_rel_path="pending")
        db.add(proj)
        db.flush()
        repo = worktree_guard.init_project_repo(proj.id, proj.slug)
        proj.repo_rel_path = to_posix_rel(repo, storage_manager.data_root)
        db.commit()
        db.refresh(proj)
        db.expunge(proj)
    return proj, repo


def test_dag_cycle_detection_and_overlap_serialization(isolated_env):
    """Kahn 算法拦截循环依赖；重叠 files_scope 自动串行化派发。"""
    with pytest.raises(DagValidationError, match="循环依赖"):
        validate_tasks_spec(
            {
                "version": 1,
                "tasks": [
                    {"key": "a", "title": "A", "depends_on": ["b"]},
                    {"key": "b", "title": "B", "depends_on": ["a"]},
                ],
            }
        )

    t1 = Task(id=1, project_id=1, task_key="t1", phase="implementation", title="T1", files_scope=["src/api/"])
    t2 = Task(id=2, project_id=1, task_key="t2", phase="implementation", title="T2", files_scope=["src/api/orders.py"])
    t3 = Task(id=3, project_id=1, task_key="t3", phase="implementation", title="T3", files_scope=["frontend/src/"])
    batch = select_non_overlapping_batch([t1, t2, t3], [], limit=3)
    assert [t.task_key for t in batch] == ["t1", "t3"]


def test_serial_scope_auto_heal_and_parallel_conflict_preserved(isolated_env):
    """P-11：串行顺手改 src/main.py 自动愈合放行；并行冲突则保留 Worktree 停在 awaiting_review。"""
    proj, repo = _make_project("Scope Test")
    with db_manager.session() as db:
        t1 = Task(
            project_id=proj.id,
            task_key="orders",
            phase="implementation",
            role="developer",
            title="订单模块",
            status="verifying",
            files_scope=["src/orders/"],
        )
        db.add(t1)
        db.commit()
        tid1 = t1.id

    wt1, br1 = worktree_guard.create_worktree(proj.id, tid1, repo)
    (wt1 / "src" / "orders").mkdir(parents=True, exist_ok=True)
    (wt1 / "src" / "orders" / "service.py").write_text("x = 1\n", encoding="utf-8")
    (wt1 / "src" / "main.py").write_text("route = 'orders'\n", encoding="utf-8")
    with db_manager.session() as db:
        row = db.get(Task, tid1)
        row.worktree_rel_path = to_posix_rel(wt1, storage_manager.data_root)
        row.branch_name = br1
        row.base_commit_sha = "main"
        db.commit()

    # 1) 串行无冲突 -> 自动愈合进 healed_scope
    res = evaluate_scope_and_heal(tid1)
    assert res["ok"] is True
    assert "src/main.py" in res["healed"]
    diff_info = inspect_task_diff(tid1)
    statuses = {f["path"]: f["scope_status"] for f in diff_info["files"]}
    assert statuses["src/orders/service.py"] == "declared_scope"
    assert statuses["src/main.py"] == "healed_scope"

    # 2) 新增并行 running 任务锁定 src/shared.py -> t1 越界改 src/shared.py 应挂起保留现场
    (wt1 / "src" / "shared.py").write_text("conflict = True\n", encoding="utf-8")
    with db_manager.session() as db:
        db.add(
            Task(
                project_id=proj.id,
                task_key="other",
                phase="implementation",
                title="并发任务",
                status="running",
                files_scope=["src/shared.py"],
            )
        )
        db.commit()

    res2 = evaluate_scope_and_heal(tid1)
    assert res2["ok"] is False
    assert "src/shared.py" in res2["conflicts"]
    assert wt1.exists()
    with db_manager.session() as db:
        assert db.get(Task, tid1).status == "awaiting_review"
        assert db.query(ActionInboxItem).filter(ActionInboxItem.item_type == "scope_conflict").count() == 1


def test_parallel_merge_conflict_aborts_and_keeps_worktree(isolated_env):
    """P-12：两并行分支改同一行，后者 merge 自动 rebase --abort 并保留现场。"""
    proj, repo = _make_project("Conflict Test")
    (repo / "src" / "common.py").write_text("VALUE = 'base'\n", encoding="utf-8")
    import subprocess
    subprocess.run(["git", "-C", str(repo), "add", "src/common.py"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@t", "commit", "-q", "-m", "base"],
        check=True,
    )

    with db_manager.session() as db:
        ta = Task(project_id=proj.id, task_key="ta", phase="implementation", title="A", files_scope=["src/common.py"])
        tb = Task(project_id=proj.id, task_key="tb", phase="implementation", title="B", files_scope=["src/common.py"])
        db.add_all([ta, tb])
        db.commit()
        ida, idb = ta.id, tb.id

    wta, bra = worktree_guard.create_worktree(proj.id, ida, repo)
    wtb, brb = worktree_guard.create_worktree(proj.id, idb, repo)
    (wta / "src" / "common.py").write_text("VALUE = 'from_a'\n", encoding="utf-8")
    (wtb / "src" / "common.py").write_text("VALUE = 'from_b'\n", encoding="utf-8")
    with db_manager.session() as db:
        ra, rb = db.get(Task, ida), db.get(Task, idb)
        ra.worktree_rel_path, ra.branch_name = to_posix_rel(wta, storage_manager.data_root), bra
        rb.worktree_rel_path, rb.branch_name = to_posix_rel(wtb, storage_manager.data_root), brb
        db.commit()

    assert merge_task_worktree(ida)["merged"] is True
    res_b = merge_task_worktree(idb)
    assert res_b["merged"] is False
    assert res_b["conflict"] is True
    assert wtb.exists()
    with db_manager.session() as db:
        assert db.get(Task, idb).status == "awaiting_review"


def test_reject_preserves_thread_and_blocks_zero_diff_rework(isolated_env):
    """P-14：打回保留 Worktree 与 codex_thread_id；零改动重提被硬拦截。"""
    proj, repo = _make_project("Rework Test")
    with db_manager.session() as db:
        t = Task(project_id=proj.id, task_key="tw", phase="implementation", title="Rework", status="awaiting_review", files_scope=["src/"])
        db.add(t)
        db.flush()
        db.add(AgentRun(project_id=proj.id, task_id=t.id, agent_role="developer", status="completed", codex_thread_id="thr-keep-42"))
        db.commit()
        tid = t.id

    wt, br = worktree_guard.create_worktree(proj.id, tid, repo)
    (wt / "src" / "mod.py").write_text("v = 1\n", encoding="utf-8")
    with db_manager.session() as db:
        row = db.get(Task, tid)
        row.worktree_rel_path, row.branch_name = to_posix_rel(wt, storage_manager.data_root), br
        db.commit()

    rej = review_task(tid, "reject", "请补充边界校验")
    assert rej["resume_thread_id"] == "thr-keep-42"
    assert wt.exists()

    ok_zero, msg = check_rework_substance(tid)
    assert ok_zero is False
    assert "Tree Hash" in msg

    (wt / "src" / "mod.py").write_text("v = 2  # added validation\n", encoding="utf-8")
    ok_changed, _ = check_rework_substance(tid)
    assert ok_changed is True
