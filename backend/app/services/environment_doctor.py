"""宿主机工具链环境诊断器（EnvironmentDoctor，FR-07 / P-04 / P-07）。

采用 asyncio.gather 并发探测 + 60s 内存 TTL 缓存（支持 force_refresh），
消除串行探测阻塞与设置页首次加载瞬态超时问题。
"""

from __future__ import annotations

import asyncio
import os
import platform
import tempfile
import time
from dataclasses import dataclass
from typing import Any

from app.services.process_supervisor import (
    ExecutableNotFoundError,
    process_supervisor,
    resolve_executable,
)

_CACHE_TTL_SECONDS = 60.0
_cached_report: dict[str, Any] | None = None
_cached_at: float = 0.0


@dataclass(frozen=True)
class _ToolSpec:
    name: str
    version_args: tuple[str, ...]
    missing_guidance: str


_TOOL_SPECS: tuple[_ToolSpec, ...] = (
    _ToolSpec("python", ("--version",), "请安装 Python 3.11+ 并加入系统 PATH。"),
    _ToolSpec("node", ("--version",), "请安装 Node.js 20+ 并加入系统 PATH。"),
    _ToolSpec("npm", ("--version",), "请随 Node.js 一并安装 npm。"),
    _ToolSpec("git", ("--version",), "请安装 Git 并确保在 PATH 中可用。"),
    _ToolSpec("codex", ("--version",), "请运行 `npm install -g @openai/codex` 并执行 `codex login`。"),
    _ToolSpec("java", ("-version",), "Java 项目需要 JDK 17+；未安装时可切换为静态代码生成模式。"),
    _ToolSpec("mvn", ("--version",), "Java Maven 项目需要安装 Apache Maven 并配置 PATH。"),
    _ToolSpec("go", ("version",), "Go 项目需要安装 Go 工具链；当前机器缺失时将自动降级为代码生成+静态检查模式。"),
    _ToolSpec(
        "xcodebuild",
        ("-version",),
        "iOS 原生编译与模拟器仅支持 macOS + Xcode；当前环境将自动降级为代码生成+静态检查模式。",
    ),
)


def _extract_version(stdout: str, stderr: str) -> str:
    combined = (stdout + "\n" + stderr).strip()
    for line in combined.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned[:120]
    return ""


async def _probe_single_tool(spec: _ToolSpec, cwd: str) -> dict[str, Any]:
    try:
        resolved = resolve_executable(spec.name)
    except ExecutableNotFoundError:
        guidance = spec.missing_guidance
        if spec.name == "xcodebuild" and os.name == "nt":
            guidance = "Windows 不支持原生 Xcode 编译；平台将优雅降级为代码生成 + 静态检查模式，原生构建请在 macOS 上验收。"
        return {
            "tool": spec.name,
            "available": False,
            "version": "",
            "resolved_path": "",
            "guidance": guidance,
        }

    result = await process_supervisor.run_command(
        [spec.name, *spec.version_args],
        cwd=cwd,
        timeout=10.0,
    )
    version = _extract_version(result.stdout, result.stderr)
    return {
        "tool": spec.name,
        "available": result.returncode == 0 or bool(version),
        "version": version,
        "resolved_path": resolved,
        "guidance": "" if result.returncode == 0 else spec.missing_guidance,
    }


def invalidate_environment_cache() -> None:
    """清空环境探测缓存（供测试或显式刷新调用）。"""
    global _cached_report, _cached_at
    _cached_report = None
    _cached_at = 0.0


async def probe_host_environment(*, force_refresh: bool = False) -> dict[str, Any]:
    """并发探测全部已知工具链并返回结构化诊断报告（带 60s TTL 缓存）。"""
    global _cached_report, _cached_at
    now = time.monotonic()
    if not force_refresh and _cached_report is not None and (now - _cached_at) < _CACHE_TTL_SECONDS:
        return _cached_report

    cwd = tempfile.gettempdir()
    tools = list(await asyncio.gather(*(_probe_single_tool(s, cwd) for s in _TOOL_SPECS)))
    report: dict[str, Any] = {
        "os_name": os.name,
        "os_release": f"{platform.system()} {platform.release()}",
        "platform_tag": platform.platform(),
        "tools": tools,
    }
    _cached_report = report
    _cached_at = now
    return report
