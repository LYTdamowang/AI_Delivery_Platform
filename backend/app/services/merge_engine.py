"""结构化双栏 Diff 提取、Scope 自动愈合与 Pre-merge Rebase 安全合并引擎（M2-T2 / P-11 / P-12 / P-14）。"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.dag_scheduler import normalize_scope_entry, path_matches_scope
from app.services.event_bus import event_bus
from app.services.worktree_guard import (
    WorktreeCorruptedError,
    WorktreeError,
    WorktreeMergeConflictError,
    worktree_guard,
)

# 严禁自动愈合扩权的受保护配置前缀
_PROTECTED_PREFIXES = (".gitattributes", ".delivery/locked", ".env")


def _run_git_raw(cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, shell=False)


def _parse_unified_diff_to_split(diff_text: str) -> list[dict[str, Any]]:
    """将单个文件的 unified diff 解析为左右双栏行序列（old_line / new_line / type / content）。"""
    rows: list[dict[str, Any]] = []
    old_ln = 0
    new_ln = 0
    for line in diff_text.splitlines():
        if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file mode", "deleted file mode")):
            continue
        if line.startswith("@@"):
            rows.append({"type": "hunk", "old_line": None, "new_line": None, "old_text": line, "new_text": line})
            parts = line.split()
            for p in parts:
                if p.startswith("-") and "," in p:
                    old_ln = int(p[1:].split(",")[0])
                elif p.startswith("-"):
                    old_ln = int(p[1:])
                elif p.startswith("+") and "," in p:
                    new_ln = int(p[1:].split(",")[0])
                elif p.startswith("+"):
                    new_ln = int(p[1:])
            continue
        if line.startswith("-"):
            rows.append({"type": "del", "old_line": old_ln, "new_line": None, "old_text": line[1:], "new_text": ""})
            old_ln += 1
        elif line.startswith("+"):
            rows.append({"type": "add", "old_line": None, "new_line": new_ln, "old_text": "", "new_text": line[1:]})
            new_ln += 1
        elif line.startswith(" "):
            rows.append({"type": "ctx", "old_line": old_ln, "new_line": new_ln, "old_text": line[1:], "new_text": line[1:]})
            old_ln += 1
            new_ln += 1
    return rows


_PLATFORM_AUDIT_PREFIXES = (
    "docs/04-development/task-logs/",
    "artifacts/diagrams/",
    "artifacts/screenshots/",
    "artifacts/reports/",
)


def _is_platform_audit_path(rel_path: str) -> bool:
    norm = normalize_scope_entry(rel_path)
    return norm.startswith(_PLATFORM_AUDIT_PREFIXES) or ("/stage-report-" in f"/{norm}" and norm.endswith(".md"))


def _scope_status(rel_path: str, declared: list[str], healed: list[str]) -> str:
    if not declared or _is_platform_audit_path(rel_path):
        return "declared_scope"
    if path_matches_scope(rel_path, declared):
        return "declared_scope"
    if path_matches_scope(rel_path, healed):
        return "healed_scope"
    return "out_of_scope"


def _load_task_and_repo(task_id: int) -> tuple[Task, Project, Path, Path | None]:
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise LookupError(f"任务不存在: {task_id}")
        proj = db.get(Project, task.project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {task.project_id}")
        db.expunge(task)
        db.expunge(proj)
    repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
    wt_path = (storage_manager.data_root / task.worktree_rel_path).resolve() if task.worktree_rel_path else None
    return task, proj, repo_path, wt_path


def _collect_changed_paths(wt_path: Path, repo_path: Path, base_ref: str) -> list[str]:
    """合并已提交差异与未提交/未跟踪变更文件列表。"""
    changed: set[str] = set(worktree_guard.list_changed_files(wt_path, repo_path))
    diff_cp = _run_git_raw(wt_path, ["diff", "--name-only", f"{base_ref}...HEAD"])
    if diff_cp.returncode == 0:
        for ln in diff_cp.stdout.splitlines():
            p = ln.strip().replace("\\", "/")
            if p:
                changed.add(p)
    return sorted(changed)


def extract_commit_split_diff(repo_path: Path, sha: str, declared: list[str] | None = None, healed: list[str] | None = None) -> list[dict[str, Any]]:
    """提取任意提交（含 --no-ff 双父 Merge Commit 与根提交）的双栏结构化 Diff。"""
    subj = _run_git_raw(repo_path, ["log", "-1", "--format=%s", sha]).stdout.strip()
    if subj.startswith("chore(seal):"):
        return []
    dec = declared or []
    heal = healed or []
    has_parent = _run_git_raw(repo_path, ["rev-parse", "--verify", f"{sha}^1"]).returncode == 0
    if has_parent:
        names_cp = _run_git_raw(repo_path, ["diff", "--name-only", f"{sha}^1", sha])
        names = [ln.strip().replace("\\", "/") for ln in names_cp.stdout.splitlines() if ln.strip()]
        return [
            {
                "path": name,
                "change_type": "merged",
                "scope_status": _scope_status(name, dec, heal),
                "rows": _parse_unified_diff_to_split(_run_git_raw(repo_path, ["diff", f"{sha}^1", sha, "--", name]).stdout),
            }
            for name in names
        ]
    names_cp = _run_git_raw(repo_path, ["show", "--root", "--name-only", "--pretty=format:", sha])
    names = [ln.strip().replace("\\", "/") for ln in names_cp.stdout.splitlines() if ln.strip()]
    return [
        {
            "path": name,
            "change_type": "added",
            "scope_status": _scope_status(name, dec, heal),
            "rows": _parse_unified_diff_to_split(_run_git_raw(repo_path, ["show", "--root", "--pretty=format:", sha, "--", name]).stdout),
        }
        for name in names
    ]


def _empty_or_merged_diff(task: Task, repo_path: Path, base_ref: str, declared: list[str], healed: list[str]) -> dict[str, Any]:
    files = extract_commit_split_diff(repo_path, task.merged_commit_sha, declared, healed) if task.merged_commit_sha else []
    return {"task_id": task.id, "task_key": task.task_key, "base_ref": base_ref, "worktree_alive": False, "files_scope": declared, "healed_scope": healed, "out_of_scope_files": [f["path"] for f in files if f["scope_status"] == "out_of_scope"], "files": files}


def inspect_task_diff(task_id: int) -> dict[str, Any]:
    """生成任务相对基准分支的结构化双栏 Diff（标注 scope_status）。"""
    task, _proj, repo_path, wt_path = _load_task_and_repo(task_id)
    base_ref = task.base_commit_sha or "main"
    declared, healed = list(task.files_scope or []), list(task.healed_scope or [])
    if wt_path is None or not wt_path.exists():
        return _empty_or_merged_diff(task, repo_path, base_ref, declared, healed)
    try:
        worktree_guard.verify_worktree(wt_path, repo_path, quarantine=False)
        names = _collect_changed_paths(wt_path, repo_path, base_ref)
    except WorktreeError:
        task_ref, _p, _r, _w = _load_task_and_repo(task_id)
        if task_ref.merged_commit_sha:
            return _empty_or_merged_diff(task_ref, repo_path, base_ref, declared, healed)
        raise
    files: list[dict[str, Any]] = []
    for name in names:
        diff_cp = _run_git_raw(wt_path, ["diff", base_ref, "--", name])
        if diff_cp.stdout.strip():
            rows = _parse_unified_diff_to_split(diff_cp.stdout)
            change_type = "modified"
        else:
            full = (wt_path / name).resolve()
            if full.is_file() and full.is_relative_to(wt_path):
                content = full.read_text(encoding="utf-8", errors="replace").splitlines()[:400]
                rows = [
                    {"type": "add", "old_line": None, "new_line": i + 1, "old_text": "", "new_text": ln}
                    for i, ln in enumerate(content)
                ]
                change_type = "added"
            else:
                rows = []
                change_type = "deleted"
        files.append(
            {
                "path": name,
                "change_type": change_type,
                "scope_status": _scope_status(name, declared, healed),
                "rows": rows,
            }
        )
    return {
        "task_id": task.id,
        "task_key": task.task_key,
        "base_ref": base_ref,
        "worktree_alive": True,
        "files_scope": declared,
        "healed_scope": healed,
        "out_of_scope_files": [f["path"] for f in files if f["scope_status"] == "out_of_scope"],
        "files": files,
    }


def evaluate_scope_and_heal(task_id: int) -> dict[str, Any]:
    """范围校验与串行越界自动愈合（P-11）。"""
    diff_info = inspect_task_diff(task_id)
    out_files = [normalize_scope_entry(p) for p in diff_info["out_of_scope_files"]]
    if not out_files:
        return {"ok": True, "healed": [], "conflicts": []}

    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            return {"ok": False, "healed": [], "conflicts": out_files}
        other_running = (
            db.query(Task)
            .filter(Task.project_id == task.project_id, Task.id != task_id, Task.status == "running")
            .all()
        )
        locked_paths: list[str] = []
        for other in other_running:
            locked_paths.extend(list(other.files_scope or []))
            locked_paths.extend(list(other.healed_scope or []))

        healed: list[str] = []
        conflicts: list[str] = []
        for rel in out_files:
            is_protected = any(rel == pf or rel.startswith(pf) for pf in _PROTECTED_PREFIXES)
            is_locked = bool(locked_paths) and path_matches_scope(rel, locked_paths)
            if is_protected or is_locked:
                conflicts.append(rel)
            else:
                healed.append(rel)

        if conflicts:
            task.status = "awaiting_review"
            db.add(ActionInboxItem(project_id=task.project_id, task_id=task.id, item_type="scope_conflict", status="open", title=f"并行范围冲突待确认：{task.task_key}", payload={"conflict_files": conflicts, "healed_candidates": healed}))
            db.commit()
            event_bus.publish("scope.conflict", f"任务 {task.task_key} 改动越界且与并行任务/保护文件冲突，保留现场待决策", project_id=task.project_id, task_id=task.id, severity="warning", actor="MergeEngine", why_reason=f"冲突文件：{', '.join(conflicts)}", next_action="在双栏 Diff 视图选择批准扩权、丢弃越界文件或打回")
            return {"ok": False, "healed": [], "conflicts": conflicts}

        merged_healed = sorted(set(list(task.healed_scope or []) + healed))
        task.healed_scope = merged_healed
        proj_id = task.project_id
        task_key = task.task_key
        db.commit()

    event_bus.publish(
        "scope.auto_healed",
        f"串行任务 {task_key} 无冲突扩改已自动愈合放行（{len(healed)} 个文件）",
        project_id=proj_id,
        task_id=task_id,
        actor="MergeEngine",
        why_reason="目标文件非受保护配置且未被并行任务锁定（P-11）",
        next_action="继续进入验证与安全合并",
        details={"healed_files": healed},
    )
    return {"ok": True, "healed": healed, "conflicts": []}


def check_rework_substance(task_id: int) -> tuple[bool, str]:
    """打回重做完结时校验 Worktree Tree Hash 是否发生实质变更（P-14）。"""
    task, _proj, repo_path, wt_path = _load_task_and_repo(task_id)
    if not task.last_tree_hash or wt_path is None or not wt_path.exists():
        return True, ""
    current_hash = worktree_guard.compute_tree_hash(wt_path, repo_path)
    if current_hash == task.last_tree_hash:
        return False, "打回重做未检测到实质代码变更（Tree Hash 完全一致，P-14 硬拦截）"
    return True, current_hash


def merge_task_worktree(task_id: int) -> dict[str, Any]:
    """Pre-merge Rebase + 安全合并 + 清理 Worktree（冲突自动 abort 保现场，P-12）。"""
    task, _proj, repo_path, wt_path = _load_task_and_repo(task_id)
    if wt_path is None or not wt_path.exists():
        raise WorktreeError(f"任务 {task.task_key} 无活跃 Worktree 可合并")
    branch = task.branch_name or f"task/{task.id}"
    try:
        sha = worktree_guard.rebase_and_merge(
            wt_path,
            repo_path,
            branch,
            f"feat({task.task_key}): {task.title}",
            target_branch="main",
        )
    except WorktreeMergeConflictError as exc:
        with db_manager.session() as db:
            row = db.get(Task, task_id)
            if row is not None:
                row.status = "awaiting_review"
                db.add(
                    ActionInboxItem(
                        project_id=row.project_id,
                        task_id=row.id,
                        item_type="scope_conflict",
                        status="open",
                        title=f"合并冲突待处理：{row.task_key}",
                        payload={"conflict_reason": str(exc), "branch": branch},
                    )
                )
                db.commit()
        event_bus.publish(
            "merge.conflict",
            f"任务 {task.task_key} 合并冲突，已自动 rebase --abort 保留完整现场（P-12）",
            project_id=task.project_id,
            task_id=task.id,
            severity="warning",
            actor="MergeEngine",
            why_reason=str(exc),
            next_action="在工作台审阅冲突后处理或打回重试",
        )
        return {"merged": False, "conflict": True, "reason": str(exc)}
    except WorktreeCorruptedError:
        raise

    # 先提交完成态与清理 worktree_rel_path，防止 Windows WinError 32 阻塞并发 Diff 读取导致状态撕裂
    with db_manager.session() as db:
        row = db.get(Task, task_id)
        if row is not None:
            row.status = "completed"
            row.merged_commit_sha = sha or None
            row.worktree_rel_path = None
            row.completed_at = datetime.now(UTC)
            db.commit()
    try:
        worktree_guard.remove_worktree(wt_path, repo_path, branch_name=branch, delete_branch=True)
    except (OSError, WorktreeError) as exc:
        event_bus.publish("worktree.cleanup_deferred", f"任务 {task.task_key} 已合并，Worktree 延迟清理：{exc}", project_id=task.project_id, task_id=task.id, severity="warning", actor="MergeEngine")

    event_bus.publish(
        "task.merged",
        f"任务 {task.task_key} 已安全合并至 main（{sha[:8]}）",
        project_id=task.project_id,
        task_id=task.id,
        actor="MergeEngine",
        why_reason="Scope 校验与 Pre-merge Rebase 全部通过",
        next_action="解锁下游 DAG 任务",
        details={"merged_commit_sha": sha},
    )
    return {"merged": True, "conflict": False, "merged_commit_sha": sha}


def review_task(task_id: int, action: str, note: str = "") -> dict[str, Any]:
    """处理人工评审决议：approve / approve_expand_scope / discard_extra / reject。"""
    task, _proj, repo_path, wt_path = _load_task_and_repo(task_id)
    if action == "reject":
        if wt_path is not None and wt_path.exists():
            tree_hash = worktree_guard.compute_tree_hash(wt_path, repo_path)
        else:
            tree_hash = task.last_tree_hash
        with db_manager.session() as db:
            row = db.get(Task, task_id)
            if row is None:
                raise LookupError(f"任务不存在: {task_id}")
            last_run = (
                db.query(AgentRun)
                .filter(AgentRun.task_id == task_id, AgentRun.codex_thread_id.isnot(None))
                .order_by(AgentRun.id.desc())
                .first()
            )
            resume_tid = last_run.codex_thread_id if last_run else None
            row.status = "ready"
            row.last_tree_hash = tree_hash
            row.reject_reason = note.strip() or "人工打回要求完善修改"
            row.qa_round += 1
            db.commit()
        event_bus.publish(
            "task.rejected",
            f"任务 {task.task_key} 已打回（保留 Worktree 与会话 {resume_tid or '无'}）",
            project_id=task.project_id,
            task_id=task_id,
            actor="human",
            why_reason=note or "要求实质改动后重提",
            next_action="下轮重跑强制校验 Tree Hash 防零改动敷衍（P-14）",
            details={"resume_thread_id": resume_tid, "last_tree_hash": tree_hash},
        )
        return {"action": "reject", "status": "ready", "resume_thread_id": resume_tid, "last_tree_hash": tree_hash}

    if action == "approve_expand_scope":
        diff_info = inspect_task_diff(task_id)
        with db_manager.session() as db:
            row = db.get(Task, task_id)
            if row is not None:
                row.healed_scope = sorted(set(list(row.healed_scope or []) + diff_info["out_of_scope_files"]))
                db.commit()
    elif action == "discard_extra" and wt_path is not None and wt_path.exists():
        diff_info = inspect_task_diff(task_id)
        for rel in diff_info["out_of_scope_files"]:
            _run_git_raw(wt_path, ["checkout", "--", rel])
            candidate = (wt_path / rel).resolve()
            if candidate.is_file() and candidate.is_relative_to(wt_path):
                if _run_git_raw(wt_path, ["ls-files", "--error-unmatch", "--", rel]).returncode != 0:
                    candidate.unlink(missing_ok=True)
    elif action != "approve":
        raise ValueError(f"不支持的审阅动作: {action}")

    merged = merge_task_worktree(task_id)
    return {"action": action, **merged}
