"""外置 JSONL 原始运行黑匣子日志服务（P-01 / FR-08）。

所有 Agent 原始日志一律写入 DATA_ROOT/runtime/runs/<project_id>/<run_id>.jsonl，
严禁写入客户项目 Git 仓库，落盘前强制经 utils.redact 脱敏。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.storage import storage_manager, to_posix_rel
from app.utils.redact import redact_data, redact_text


def run_log_path(project_id: int, run_id: int) -> Path:
    """返回指定 AgentRun 的外置 JSONL 黑匣子绝对路径。"""
    return (storage_manager.runs_dir / str(project_id) / f"{run_id}.jsonl").resolve()


def run_log_rel_path(project_id: int, run_id: int) -> str:
    """返回相对于 DATA_ROOT 的 POSIX 日志路径（供存入 DB）。"""
    return to_posix_rel(run_log_path(project_id, run_id), storage_manager.data_root)


def append_run_log(
    project_id: int,
    run_id: int,
    level: str,
    kind: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> Path | None:
    """追加一条脱敏 JSONL 记录至外置 runtime/runs/ 目录。"""
    path = run_log_path(project_id, run_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "level": level,
            "kind": kind,
            "message": redact_text(message or ""),
            "details": redact_data(details or {}),
        }
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return path
    except OSError:
        return None


def read_run_logs(
    project_id: int,
    run_id: int,
    *,
    offset: int = 0,
    limit: int = 200,
) -> tuple[int, list[dict[str, Any]]]:
    """分页读取指定 AgentRun 的 JSONL 黑匣子日志，返回 (总行数, 当前页列表)。"""
    path = run_log_path(project_id, run_id)
    if not path.is_file():
        return 0, []
    try:
        raw_lines = [
            ln.strip()
            for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    except OSError:
        return 0, []

    total = len(raw_lines)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 1000))
    entries: list[dict[str, Any]] = []
    for line in raw_lines[safe_offset : safe_offset + safe_limit]:
        try:
            parsed = json.loads(line)
            entries.append(parsed if isinstance(parsed, dict) else {"message": str(parsed)})
        except ValueError:
            entries.append({"level": "info", "kind": "raw", "message": line, "details": {}})
    return total, entries
