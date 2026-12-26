"""Codex 运行时配置与额度看板服务（支持官方账号与第三方 API Provider）。"""

from __future__ import annotations

import json
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.executors.base import ExecutionRequest, ExecutionStatus
from app.executors.codex_app_server import CodexAppServerExecutor
from app.models import AgentRun, Event, Project
from app.services.codex_provider_discovery import discover_codex_providers
from app.services.process_supervisor import (
    ExecutableNotFoundError,
    process_supervisor,
    resolve_executable,
)

_ALLOWED_EXECUTORS = {"app_server", "exec", "mock"}
_ALLOWED_APPROVAL = {"on-request", "untrusted", "never"}
_ALLOWED_CLI_NAMES = {"codex", "codex.exe", "codex.cmd", "codex.bat"}
_PROVIDER_RE = re.compile(r"^[a-zA-Z0-9._-]{0,64}$")
_MODEL_RE = re.compile(r"^[a-zA-Z0-9._:/\[\]-]{0,128}$")

_DEFAULTS: dict[str, Any] = {
    "executor": "app_server",
    "cli_path": "codex",
    "approval_policy": "on-request",
    "max_concurrency": 2,
    "model_provider": "",
    "model": "",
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


def resolve_effective_channel(
    cfg: dict[str, Any] | None = None,
    discovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """计算当前生效的 API 渠道与模型（平台设置优先，空串则回退 config.toml 默认）。"""
    c = cfg if cfg is not None else load_codex_settings()
    d = discovery if discovery is not None else discover_codex_providers()
    eff_provider = str(c.get("model_provider") or d.get("default_provider") or "openai").strip() or "openai"
    eff_model = str(c.get("model") or d.get("default_model") or "").strip()
    is_third_party = eff_provider.lower() != "openai"
    matched = next((p for p in d.get("providers") or [] if p.get("id") == eff_provider), None)
    return {
        "effective_provider": eff_provider,
        "effective_model": eff_model,
        "is_third_party": is_third_party,
        "env_key_present": bool(matched and matched.get("env_key_present")),
        "discovery": d,
    }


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
    if updates.get("model_provider") is not None:
        mp = str(updates["model_provider"]).strip()
        if not _PROVIDER_RE.match(mp):
            raise ValueError("model_provider 仅允许字母、数字、点、下划线与连字符（最长 64）")
        cur["model_provider"] = mp
    if updates.get("model") is not None:
        md = str(updates["model"]).strip()
        if not _MODEL_RE.match(md):
            raise ValueError("model 格式不合法（最长 128 字符）")
        cur["model"] = md

    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


async def check_cli_status(cli_path: str | None = None) -> dict[str, Any]:
    cfg = load_codex_settings()
    exe = cli_path or cfg["cli_path"]
    ch = resolve_effective_channel(cfg)
    auth_mode = "third_party_api" if ch["is_third_party"] else "chatgpt_oauth"
    try:
        resolved = resolve_executable(exe)
    except ExecutableNotFoundError:
        return {
            "installed": False,
            "authenticated": False,
            "auth_mode": auth_mode,
            "effective_provider": ch["effective_provider"],
            "effective_model": ch["effective_model"],
            "version": "",
            "resolved_path": "",
            "message": "未检测到 codex 可执行文件，请运行 `npm install -g @openai/codex`。",
        }

    cwd = tempfile.gettempdir()
    ver = await process_supervisor.run_command([resolved, "--version"], cwd=cwd, timeout=10.0)
    version = (ver.stdout + ver.stderr).strip().splitlines()[0][:100] if (ver.stdout + ver.stderr).strip() else ""
    auth = await process_supervisor.run_command([resolved, "login", "status"], cwd=cwd, timeout=15.0)
    oauth_ok = auth.returncode == 0
    raw_msg = (auth.stdout + auth.stderr).strip().splitlines()[0][:160] if (auth.stdout + auth.stderr).strip() else ""

    if ch["is_third_party"] or (not oauth_ok and ch["env_key_present"]):
        authed = True
        msg = f"第三方 API 模式（provider={ch['effective_provider']}，免 ChatGPT 登录，可通过握手 Ping 验证）"
    else:
        authed = oauth_ok
        msg = raw_msg or ("Codex 已登录" if oauth_ok else "Codex 未登录，请执行 `codex login` 或切换第三方 Provider")

    return {
        "installed": True,
        "authenticated": authed,
        "auth_mode": auth_mode,
        "effective_provider": ch["effective_provider"],
        "effective_model": ch["effective_model"],
        "version": version,
        "resolved_path": resolved,
        "message": msg,
    }


async def test_connection(*, run_ping: bool = False) -> dict[str, Any]:
    cfg = load_codex_settings()
    ch = resolve_effective_channel(cfg)
    status = await check_cli_status(cfg["cli_path"])
    result: dict[str, Any] = {
        "ok": bool(status["installed"] and status["authenticated"]),
        "status": status,
        "reply": "",
        "error": "",
        "rate_limits": None,
    }
    # 第三方 API 免官方登录门禁：只要 CLI 已安装即允许直接发起真实 app-server 握手 Ping
    if not run_ping or not status["installed"]:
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
                model_provider=cfg.get("model_provider") or None,
                model=cfg.get("model") or None,
                timeout_seconds=60.0,
            )
        )
        if not ch["is_third_party"]:
            limits = await executor.read_rate_limits(tmpdir)
            if limits.get("available"):
                result["rate_limits"] = limits.get("data")
    result["ok"] = exec_res.status == ExecutionStatus.COMPLETED
    result["reply"] = exec_res.output
    result["error"] = exec_res.error_message
    return result


async def get_quota_summary() -> dict[str, Any]:
    cfg = load_codex_settings()
    ch = resolve_effective_channel(cfg)
    if ch["is_third_party"]:
        live: dict[str, Any] = {
            "available": False,
            "mode": "third_party_api",
            "provider": ch["effective_provider"],
            "model": ch["effective_model"],
            "message": f"当前使用第三方 API 渠道（{ch['effective_provider']}），按 Token 计费无官方订阅窗口，请参考上方平台统计的今日 / 近 7 天 Token 用量。",
            "data": None,
        }
    else:
        executor = CodexAppServerExecutor(cli_path=cfg["cli_path"])
        with tempfile.TemporaryDirectory(prefix="codex_v2_quota_") as tmpdir:
            live = await executor.read_rate_limits(tmpdir)
            live["mode"] = "chatgpt_oauth"

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)

    with db_manager.session() as db:
        runs = db.query(AgentRun).all()
        projects = {p.id: p.name for p in db.query(Project).all()}
        quota_events = db.query(Event).filter(Event.event_type == "quota.hit").order_by(Event.id.desc()).limit(10).all()

    def _agg(subset: list[AgentRun]) -> dict[str, int]:
        inp = sum(int(r.input_tokens or 0) for r in subset)
        out = sum(int(r.output_tokens or 0) for r in subset)
        return {"runs": len(subset), "input_tokens": inp, "output_tokens": out, "total_tokens": inp + out}

    def _utc(dt: datetime | None) -> datetime:
        if dt is None:
            return now
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)

    return {
        "active_runs": sum(1 for r in runs if r.status == "running"),
        "max_concurrency": cfg["max_concurrency"],
        "live_rate_limits": live,
        "today": _agg([r for r in runs if _utc(r.started_at) >= today_start]),
        "last_7d": _agg([r for r in runs if _utc(r.started_at) >= week_ago]),
        "total": _agg(runs),
        "quota_hits": [
            {"id": e.id, "project_name": projects.get(e.project_id or 0, "系统"), "summary": e.summary, "created_at": e.created_at.isoformat() if e.created_at else None}
            for e in quota_events
        ],
    }
