"""Codex 运行时配置与官方实时额度看板服务（配置存于 DATA_ROOT/db/codex_settings.json）。"""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.executors.base import ExecutionRequest, ExecutionStatus
from app.executors.codex_app_server import CodexAppServerExecutor
from app.models import AgentRun, Event, Project
from app.services.process_supervisor import (
    ExecutableNotFoundError,
    process_supervisor,
    resolve_executable,
)

_ALLOWED_EXECUTORS = {"app_server", "exec", "mock"}
_ALLOWED_APPROVAL = {"on-request", "untrusted", "never"}
_ALLOWED_CLI_NAMES = {"codex", "codex.exe", "codex.cmd", "codex.bat"}

_DEFAULTS: dict[str, Any] = {
    "executor": "app_server",
    "cli_path": "codex",
    "approval_policy": "on-request",
    "max_concurrency": 2,
}


def _settings_path() -> Path:
    return (storage_manager.data_root / "db" / "codex_settings.json").resolve()


def _validate_cli_path(raw: str) -> str:
    cleaned = raw.strip() or "codex"
    if Path(cleaned).name.lower() not in _ALLOWED_CLI_NAMES:
        raise ValueError("cli_path 只允许指向 codex 可执行文件（codex / codex.exe / codex.cmd / codex.bat）")
    return cleaned


def load_codex_settings() -> dict[str, Any]:
    path = _settings_path()
    data = dict(_DEFAULTS)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: v for k, v in loaded.items() if k in _DEFAULTS})
        except (OSError, ValueError):
            pass
    return data


def save_codex_settings(updates: dict[str, Any]) -> dict[str, Any]:
    cur = load_codex_settings()
    if updates.get("executor") is not None:
        ex = str(updates["executor"]).strip()
        if ex not in _ALLOWED_EXECUTORS:
            raise ValueError(f"executor 必须是 {sorted(_ALLOWED_EXECUTORS)}")
        cur["executor"] = ex
    if updates.get("approval_policy") is not None:
        pol = str(updates["approval_policy"]).strip()
        if pol not in _ALLOWED_APPROVAL:
            raise ValueError(f"approval_policy 必须是 {sorted(_ALLOWED_APPROVAL)}")
        cur["approval_policy"] = pol
    if updates.get("cli_path") is not None:
        cur["cli_path"] = _validate_cli_path(str(updates["cli_path"]))
    if updates.get("max_concurrency") is not None:
        val = int(updates["max_concurrency"])
        if val < 1 or val > 10:
            raise ValueError("max_concurrency 需在 1~10 之间")
        cur["max_concurrency"] = val

    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


async def check_cli_status(cli_path: str | None = None) -> dict[str, Any]:
    exe = cli_path or load_codex_settings()["cli_path"]
    try:
        resolved = resolve_executable(exe)
    except ExecutableNotFoundError:
        return {
            "installed": False,
            "authenticated": False,
            "version": "",
            "resolved_path": "",
            "message": "未检测到 codex 可执行文件，请运行 `npm install -g @openai/codex` 后执行 `codex login`。",
        }

    cwd = tempfile.gettempdir()
    ver = await process_supervisor.run_command([resolved, "--version"], cwd=cwd, timeout=10.0)
    version = (ver.stdout + ver.stderr).strip().splitlines()[0][:100] if (ver.stdout + ver.stderr).strip() else ""
    auth = await process_supervisor.run_command([resolved, "login", "status"], cwd=cwd, timeout=15.0)
    authed = auth.returncode == 0
    raw_msg = (auth.stdout + auth.stderr).strip().splitlines()[0][:160] if (auth.stdout + auth.stderr).strip() else ""
    return {
        "installed": True,
        "authenticated": authed,
        "version": version,
        "resolved_path": resolved,
        "message": raw_msg or ("Codex 已登录" if authed else "Codex 未登录，请执行 `codex login`"),
    }


async def test_connection(*, run_ping: bool = False) -> dict[str, Any]:
    cfg = load_codex_settings()
    status = await check_cli_status(cfg["cli_path"])
    result: dict[str, Any] = {
        "ok": bool(status["installed"] and status["authenticated"]),
        "status": status,
        "reply": "",
        "error": "",
        "rate_limits": None,
    }
    if not run_ping or not result["ok"]:
        return result

    executor = CodexAppServerExecutor(cli_path=cfg["cli_path"])
    with tempfile.TemporaryDirectory(prefix="codex_v2_ping_") as tmpdir:
        exec_res = await executor.execute(
            ExecutionRequest(
                run_id=0,
                project_id=0,
                task_id=None,
                worktree_path=tmpdir,
                prompt="Reply with OK only.",
                agent_role="ping",
                sandbox_mode="read-only",
                approval_policy="never",
                timeout_seconds=60.0,
            )
        )
        limits = await executor.read_rate_limits(tmpdir)
        if limits.get("available"):
            result["rate_limits"] = limits.get("data")
    result["ok"] = exec_res.status == ExecutionStatus.COMPLETED
    result["reply"] = exec_res.output
    result["error"] = exec_res.error_message
    return result


async def get_quota_summary() -> dict[str, Any]:
    cfg = load_codex_settings()
    executor = CodexAppServerExecutor(cli_path=cfg["cli_path"])
    with tempfile.TemporaryDirectory(prefix="codex_v2_quota_") as tmpdir:
        live = await executor.read_rate_limits(tmpdir)

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)

    with db_manager.session() as db:
        runs = db.query(AgentRun).all()
        projects = {p.id: p.name for p in db.query(Project).all()}
        quota_events = (
            db.query(Event).filter(Event.event_type == "quota.hit").order_by(Event.id.desc()).limit(10).all()
        )

    def _agg(subset: list[AgentRun]) -> dict[str, int]:
        inp = sum(int(r.input_tokens or 0) for r in subset)
        out = sum(int(r.output_tokens or 0) for r in subset)
        return {"runs": len(subset), "input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}

    def _utc(dt: datetime | None) -> datetime:
        if dt is None:
            return now
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)

    today_runs = [r for r in runs if _utc(r.started_at) >= today_start]
    week_runs = [r for r in runs if _utc(r.started_at) >= week_ago]
    active_runs = sum(1 for r in runs if r.status == "running")

    return {
        "active_runs": active_runs,
        "max_concurrency": cfg["max_concurrency"],
        "live_rate_limits": live,
        "today": _agg(today_runs),
        "last_7d": _agg(week_runs),
        "total": _agg(runs),
        "quota_hits": [
            {
                "id": e.id,
                "project_name": projects.get(e.project_id or 0, "系统"),
                "summary": e.summary,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in quota_events
        ],
    }
