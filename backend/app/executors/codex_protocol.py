"""Codex App Server 协议命令构造、MCP 自动注入与流式 Delta 聚合器（v2.1）。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Callable

from app.executors.base import ExecutionRequest

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _toml_str(val: str) -> str:
    """安全序列化为 TOML 基础字符串字面量（转义反斜杠与双引号）。"""
    return json.dumps(val, ensure_ascii=False)


def build_app_server_command_and_env(
    base_cmd: list[str],
    base_env: dict[str, str],
    req: ExecutionRequest,
) -> tuple[list[str], dict[str, str], str | None, str | None]:
    """为真实 `codex app-server` 注入 MCP、双模式鉴权与自定义 API Profile。

    返回 `(argv, env, effective_model_provider, effective_model)`。
    当 `base_cmd` 是单测 echo server 脚本（不以 `app-server` 结尾）时原样返回，
    避免向测试桩注入 CLI 专属参数。
    """
    cmd = list(base_cmd)
    env = dict(base_env)
    eff_provider = req.model_provider
    eff_model = req.model

    is_real_cli = bool(cmd) and cmd[-1] == "app-server"
    if not is_real_cli:
        return cmd, env, eff_provider, eff_model

    # 1. 自动注入平台只读 MCP server（10 工具：超长文档 TOC、规则、澄清上报、QA 判定）
    py_exe = sys.executable
    backend_str = str(BACKEND_DIR)
    cmd.extend(
        [
            "-c",
            f"mcp_servers.ai_delivery.command={_toml_str(py_exe)}",
            "-c",
            f"mcp_servers.ai_delivery.args=[{_toml_str('-m')}, {_toml_str('app.mcp.server')}]",
            "-c",
            f"mcp_servers.ai_delivery.cwd={_toml_str(backend_str)}",
        ]
    )

    # 2. 双模式连接参数：custom_api（平台 Profile）优先，其次 chatgpt_oauth 强制隔离
    if req.custom_provider_config:
        prof = req.custom_provider_config
        env["AI_DELIVERY_CUSTOM_API_KEY"] = str(prof.get("api_key") or "")
        p_name = str(prof.get("name") or "Custom API")
        p_url = str(prof.get("base_url") or "")
        cmd.extend(
            [
                "-c",
                'model_provider="platform_custom"',
                "-c",
                f"model_providers.platform_custom.name={_toml_str(p_name)}",
                "-c",
                f"model_providers.platform_custom.base_url={_toml_str(p_url)}",
                "-c",
                'model_providers.platform_custom.env_key="AI_DELIVERY_CUSTOM_API_KEY"',
                "-c",
                'model_providers.platform_custom.wire_api="responses"',
            ]
        )
        eff_provider = "platform_custom"
        eff_model = req.model or str(prof.get("model") or "").strip() or None
    elif req.connection_mode == "chatgpt_oauth" and not req.model_provider:
        cmd.extend(["--forced-login-method", "chatgpt"])
        eff_provider = "openai"

    return cmd, env, eff_provider, eff_model


class DeltaCoalescer:
    """按 (stream_kind, item_id) 以 ~80ms 窗口合并高频 Delta，避免 SSE 风暴。"""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        emit_fn: Callable[[str, str, dict[str, Any]], None],
        interval_sec: float = 0.08,
    ) -> None:
        self._loop = loop
        self._emit_fn = emit_fn
        self._interval = interval_sec
        self._buffers: dict[tuple[str, str], list[str]] = {}
        self._timer: asyncio.TimerHandle | None = None

    def push(self, stream_kind: str, item_id: str, delta: str) -> None:
        if not delta:
            return
        key = (stream_kind, item_id or "default")
        self._buffers.setdefault(key, []).append(delta)
        if self._timer is None:
            self._timer = self._loop.call_later(self._interval, self.flush_all)

    def flush_all(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if not self._buffers:
            return
        snapshot = list(self._buffers.items())
        self._buffers.clear()
        for (stream_kind, item_id), chunks in snapshot:
            text = "".join(chunks)
            if text:
                self._emit_fn(
                    "codex.delta",
                    text[:200],
                    {"kind": stream_kind, "item_id": item_id, "delta": text},
                )


def format_command_text(item: dict[str, Any]) -> str:
    cmd = item.get("command") or ""
    if isinstance(cmd, list):
        return " ".join(str(x) for x in cmd).strip()
    return str(cmd).strip()


def format_file_changes(item: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for ch in item.get("changes") or ([item] if item.get("path") else []):
        if isinstance(ch, dict) and ch.get("path"):
            p = str(ch["path"])
            if p not in paths:
                paths.append(p)
    return paths


def parse_usage_dict(usage: dict[str, Any]) -> tuple[int, int]:
    src = usage.get("total") if isinstance(usage.get("total"), dict) else usage
    inp = int(src.get("inputTokens") or src.get("input_tokens") or 0)
    out = int(src.get("outputTokens") or src.get("output_tokens") or 0)
    return inp, out
