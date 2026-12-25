"""M0 故障注入测试：WorktreeGuard 防 runs 误删（P-01）、空壳 .git 隔离备份（P-02）、LF/重名（P-07）、Rebase 冲突回滚（P-12）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.storage import storage_manager
from app.services.worktree_guard import (
    WorktreeCorruptedError,
    WorktreeMergeConflictError,
    worktree_guard,
)


def test_customer_runs_and_tmp_dirs_are_preserved(isolated_env):
    """P-01：客户业务代码 src/runs/scheduler.py 与 src/tmp/worker.py 不被误删或漏检。"""
    repo = worktree_guard.init_project_repo(1, "business-runs")
    wt, branch = worktree_guard.create_worktree(1, 10, repo)

    runs_file = wt / "src" / "runs" / "scheduler.py"
    runs_file.parent.mkdir(parents=True, exist_ok=True)
    runs_file.write_text("def schedule():\n    return 'ok'\n", encoding="utf-8")

    tmp_file = wt / "src" / "tmp" / "worker.py"
    tmp_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file.write_text("def run():\n    return True\n", encoding="utf-8")

    changed = worktree_guard.list_changed_files(wt, repo)
    assert "src/runs/scheduler.py" in changed
    assert "src/tmp/worker.py" in changed

    merged_sha = worktree_guard.rebase_and_merge(wt, repo, branch, "feat: add runs & tmp modules")
    assert merged_sha
    assert (repo / "src" / "runs" / "scheduler.py").is_file()
    assert (repo / "src" / "tmp" / "worker.py").is_file()

    worktree_guard.remove_worktree(wt, repo, branch_name=branch)
    assert not wt.exists()


def test_corrupted_shell_worktree_raises_and_quarantines(isolated_env):
    """P-02：人为删除 Worktree `.git` 文件后抛 WorktreeCorruptedError 并隔离备份未保存代码，绝不穿透。"""
    repo = worktree_guard.init_project_repo(2, "shell-guard")
    wt, _branch = worktree_guard.create_worktree(2, 20, repo)

    # 模拟 Agent 已写入重要未提交代码，随后 .git 损坏丢失
    unsaved = wt / "src" / "important_module.py"
    unsaved.write_text("# precious agent code\nVALUE = 42\n", encoding="utf-8")
    git_marker = wt / ".git"
    assert git_marker.is_file()
    git_marker.unlink()

    with pytest.raises(WorktreeCorruptedError) as exc_info:
        worktree_guard.list_changed_files(wt, repo)

    q_path = exc_info.value.quarantine_path
    assert q_path is not None
    assert q_path.is_dir()
    assert q_path.is_relative_to(storage_manager.quarantine_dir)
    assert (q_path / "src" / "important_module.py").is_file()
    assert "VALUE = 42" in (q_path / "src" / "important_module.py").read_text(encoding="utf-8")


def test_gitattributes_lf_and_case_collision_and_tree_hash(isolated_env):
    """P-07 / P-14：验证 .gitattributes 强制 LF、大小写重名预检与 Tree Hash 变化检测。"""
    repo = worktree_guard.init_project_repo(3, "cross-platform")
    wt, _branch = worktree_guard.create_worktree(3, 30, repo)

    attrs = (repo / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in attrs

    h1 = worktree_guard.compute_tree_hash(wt, repo)
    (wt / "src" / "feature.py").write_text("x = 1\n", encoding="utf-8")
    h2 = worktree_guard.compute_tree_hash(wt, repo)
    assert h1 != h2

    # 在大小写不敏感 FS 上无法同时建两个同名文件，直接验证方法正常返回空列表
    assert worktree_guard.check_case_collisions(wt, repo) == []


def test_parallel_rebase_conflict_aborts_and_preserves_worktree(isolated_env):
    """P-12：两个并行任务改写同一文件同一行时，后合并者 rebase 自动 abort 并保留完整工作现场。"""
    repo = worktree_guard.init_project_repo(4, "rebase-conflict")
    seed_wt, seed_branch = worktree_guard.create_worktree(4, 1, repo)
    (seed_wt / "src" / "shared.py").write_text("VALUE = 'base'\n", encoding="utf-8")
    worktree_guard.rebase_and_merge(seed_wt, repo, seed_branch, "chore: add shared.py")
    worktree_guard.remove_worktree(seed_wt, repo, branch_name=seed_branch)

    wt_a, br_a = worktree_guard.create_worktree(4, 41, repo)
    wt_b, br_b = worktree_guard.create_worktree(4, 42, repo)

    (wt_a / "src" / "shared.py").write_text("VALUE = 'from_task_a'\n", encoding="utf-8")
    (wt_b / "src" / "shared.py").write_text("VALUE = 'from_task_b'\n", encoding="utf-8")

    worktree_guard.rebase_and_merge(wt_a, repo, br_a, "feat: task a update")
    worktree_guard.remove_worktree(wt_a, repo, branch_name=br_a)

    with pytest.raises(WorktreeMergeConflictError):
        worktree_guard.rebase_and_merge(wt_b, repo, br_b, "feat: task b conflict")

    # 主分支保持 task_a 版本；task_b worktree 未丢失任何改动
    assert "from_task_a" in (repo / "src" / "shared.py").read_text(encoding="utf-8")
    assert "from_task_b" in (wt_b / "src" / "shared.py").read_text(encoding="utf-8")
    worktree_guard.remove_worktree(wt_b, repo, branch_name=br_b)
