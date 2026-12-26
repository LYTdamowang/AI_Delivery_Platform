"""DAG 任务图校验、拓扑排序与无重叠并行调度器（M2-T2 / P-11 / P-12）。

职责：
1. 严格校验 `docs/02-architecture/tasks.json` 结构与依赖完整性；
2. 基于 Kahn 算法进行环检测与拓扑排序；
3. 将 DAG 原子导入 `tasks` 表，仅在前置 `depends_on_ids` 全部 `completed` 时推进 `ready`；
4. 基于 `files_scope` POSIX 前缀父子重叠判定，自动将冲突候选任务串行化派发。
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.models import Task

ALLOWED_ROLES = {
    "requirement",
    "architect",
    "prototype",
    "developer",
    "fixer",
    "qa_reviewer",
    "doc_sync",
}


class DagValidationError(ValueError):
    """DAG 契约格式错误、依赖缺失或存在循环依赖。"""


def normalize_scope_entry(entry: str) -> str:
    """将 scope 路径标准化为相对 POSIX 格式（保留目录尾部斜杠语义）。"""
    clean = str(entry).strip().replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    return clean


def scopes_overlap(scope_a: list[str], scope_b: list[str]) -> bool:
    """判断两组 files_scope 是否存在同路径或目录父子重叠（P-11/P-12）。"""
    for raw_a in scope_a:
        a = normalize_scope_entry(raw_a).rstrip("/")
        if not a:
            return True
        for raw_b in scope_b:
            b = normalize_scope_entry(raw_b).rstrip("/")
            if not b:
                return True
            if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
                return True
    return False


def path_matches_scope(rel_path: str, scope: list[str]) -> bool:
    """判断单个相对 POSIX 文件路径是否落在给定 scope 清单内。"""
    p = normalize_scope_entry(rel_path)
    for raw in scope:
        s = normalize_scope_entry(raw)
        if not s:
            continue
        if s.endswith("/"):
            if p.startswith(s):
                return True
        else:
            if p == s or p.startswith(s + "/"):
                return True
    return False


def validate_tasks_spec(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """校验 tasks.json 并返回拓扑有序的任务字典列表（环依赖抛 DagValidationError）。"""
    if not isinstance(spec, dict):
        raise DagValidationError("tasks.json 必须是 JSON 对象")
    raw_tasks = spec.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise DagValidationError("tasks.json 必须包含非空 tasks 数组")

    by_key: dict[str, dict[str, Any]] = {}
    phase_default = str(spec.get("phase") or "implementation")
    for idx, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise DagValidationError(f"tasks[{idx}] 必须是对象")
        key = str(item.get("key") or "").strip()
        title = str(item.get("title") or "").strip()
        if not key or not title:
            raise DagValidationError(f"tasks[{idx}] 缺少必填 key 或 title")
        if key in by_key:
            raise DagValidationError(f"存在重复任务 key: {key}")
        role = str(item.get("role") or "developer").strip()
        if role not in ALLOWED_ROLES:
            raise DagValidationError(f"任务 {key} 角色非法: {role}")
        deps = [str(d).strip() for d in (item.get("depends_on") or []) if str(d).strip()]
        scope = [normalize_scope_entry(s) for s in (item.get("files_scope") or []) if str(s).strip()]
        by_key[key] = {
            "key": key,
            "title": title,
            "phase": str(item.get("phase") or phase_default).strip(),
            "role": role,
            "priority": int(item.get("priority") or 0),
            "depends_on": deps,
            "files_scope": scope,
            "ac_refs": [str(a).strip() for a in (item.get("ac_refs") or []) if str(a).strip()],
            "requires_review": bool(item.get("requires_review", False)),
        }

    # 依赖存在性检查
    indegree: dict[str, int] = {k: 0 for k in by_key}
    adj: dict[str, list[str]] = {k: [] for k in by_key}
    for k, node in by_key.items():
        for dep in node["depends_on"]:
            if dep == k:
                raise DagValidationError(f"任务 {k} 不能依赖自身")
            if dep not in by_key:
                raise DagValidationError(f"任务 {k} 引用了不存在的前置依赖: {dep}")
            adj[dep].append(k)
            indegree[k] += 1

    # Kahn 拓扑排序与环检测
    queue: deque[str] = deque(sorted(k for k, deg in indegree.items() if deg == 0))
    ordered: list[dict[str, Any]] = []
    while queue:
        cur = queue.popleft()
        ordered.append(by_key[cur])
        for nxt in sorted(adj[cur]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if len(ordered) != len(by_key):
        cyclic = sorted(k for k, deg in indegree.items() if deg > 0)
        raise DagValidationError(f"检测到 DAG 循环依赖: {', '.join(cyclic)}")

    return ordered


def load_tasks_json(path: Path) -> dict[str, Any]:
    """从磁盘加载并解析 tasks.json。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DagValidationError(f"无法读取 tasks.json ({path.name}): {exc}") from exc


def import_dag_tasks(project_id: int, spec: dict[str, Any]) -> list[Task]:
    """将校验后的 DAG 导入 tasks 表（幂等跳过已存在 key），返回新创建/已存在任务列表。"""
    ordered = validate_tasks_spec(spec)
    with db_manager.session() as db:
        existing = {
            t.task_key: t
            for t in db.query(Task).filter(Task.project_id == project_id).all()
        }
        key_to_id: dict[str, int] = {k: t.id for k, t in existing.items()}
        touched: list[Task] = []

        for node in ordered:
            key = node["key"]
            if key in existing:
                touched.append(existing[key])
                continue
            dep_ids = [key_to_id[d] for d in node["depends_on"] if d in key_to_id]
            task = Task(
                project_id=project_id,
                task_key=key,
                phase=node["phase"],
                role=node["role"],
                title=node["title"],
                status="pending",
                priority=node["priority"],
                depends_on_ids=dep_ids,
                files_scope=node["files_scope"],
                healed_scope=[],
                ac_refs=node["ac_refs"],
                requires_review=node["requires_review"],
            )
            db.add(task)
            db.flush()
            key_to_id[key] = task.id
            existing[key] = task
            touched.append(task)

        db.commit()
        for t in touched:
            db.refresh(t)
            db.expunge(t)
        return touched


def promote_ready_tasks(project_id: int) -> list[int]:
    """扫描项目 pending 任务：若前置依赖全部 completed 则原子推进至 ready。"""
    promoted: list[int] = []
    with db_manager.session() as db:
        tasks = db.query(Task).filter(Task.project_id == project_id).all()
        status_by_id = {t.id: t.status for t in tasks}
        for t in tasks:
            if t.status != "pending":
                continue
            deps = [int(d) for d in (t.depends_on_ids or [])]
            if all(status_by_id.get(d) == "completed" for d in deps):
                t.status = "ready"
                promoted.append(t.id)
        if promoted:
            db.commit()
    return promoted


def select_non_overlapping_batch(
    ready_tasks: list[Task],
    running_tasks: list[Task],
    limit: int = 2,
) -> list[Task]:
    """从 ready 候选中挑选互不重叠且不与 running 冲突的并行派发批次（重叠自动串行）。"""
    if limit <= 0:
        return []
    locked_scopes: list[list[str]] = [
        list(t.files_scope or []) + list(t.healed_scope or [])
        for t in running_tasks
        if t.files_scope or t.healed_scope
    ]
    sorted_ready = sorted(ready_tasks, key=lambda t: (-(t.priority or 0), t.id or 0))
    selected: list[Task] = []
    for cand in sorted_ready:
        if len(selected) >= limit:
            break
        cand_scope = list(cand.files_scope or []) + list(cand.healed_scope or [])
        if cand_scope and any(scopes_overlap(cand_scope, lk) for lk in locked_scopes):
            continue
        selected.append(cand)
        if cand_scope:
            locked_scopes.append(cand_scope)
    return selected


def build_dag_payload(project_id: int) -> dict[str, Any]:
    """构建供前端 SVG DAG 渲染的节点与边数据。"""
    with db_manager.session() as db:
        tasks = (
            db.query(Task)
            .filter(Task.project_id == project_id)
            .order_by(Task.id.asc())
            .all()
        )
        nodes = [
            {
                "id": t.id,
                "task_key": t.task_key,
                "phase": t.phase,
                "role": t.role,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "depends_on_ids": list(t.depends_on_ids or []),
                "files_scope": list(t.files_scope or []),
                "healed_scope": list(t.healed_scope or []),
                "ac_refs": list(t.ac_refs or []),
                "requires_review": t.requires_review,
                "parent_revision_of": t.parent_revision_of,
                "branch_name": t.branch_name,
                "merged_commit_sha": t.merged_commit_sha,
                "retry_count": t.retry_count,
                "qa_round": t.qa_round,
                "reject_reason": t.reject_reason,
                "wake_at": t.wake_at.isoformat() if t.wake_at else None,
            }
            for t in tasks
        ]
        edges: list[dict[str, Any]] = []
        valid_ids = {t.id for t in tasks}
        for t in tasks:
            for dep_id in (t.depends_on_ids or []):
                if int(dep_id) in valid_ids:
                    edges.append({"from_id": int(dep_id), "to_id": t.id})
        return {"project_id": project_id, "nodes": nodes, "edges": edges}
