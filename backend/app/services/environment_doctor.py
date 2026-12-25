"""宿主机工具链环境诊断器（EnvironmentDoctor，FR-07 / P-04 / P-07）。

探测常用工具链可用性、版本与完整路径，并对缺失工具给出跨平台优雅降级指引。
"""

from __future__ import annotations

import os
import platform
import tempfile
from dataclasses import dataclass

from app.services.process_supervisor import (
    ExecutableNotFoundError,
    process_supervisor,
    resolve_executable,
)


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


async def probe_host_environment() -> dict:
    """探测全部已知工具链并返回结构化诊断报告。"""
    tools: list[dict] = []
    cwd = tempfile.gettempdir()
    for spec in _TOOL_SPECS:
        try:
            resolved = resolve_executable(spec.name)
        except ExecutableNotFoundError:
            guidance = spec.missing_guidance
            if spec.name == "xcodebuild" and os.name == "nt":
                guidance = "Windows 不支持原生 Xcode 编译；平台将优雅降级为代码生成 + 静态检查模式，原生构建请在 macOS 上验收。"
            tools.append(
                {
                    "tool": spec.name,
                    "available": False,
                    "version": "",
                    "resolved_path": "",
                    "guidance": guidance,
                }
            )
            continue

        result = await process_supervisor.run_command(
            [spec.name, *spec.version_args],
            cwd=cwd,
            timeout=10.0,
        )
        version = _extract_version(result.stdout, result.stderr)
        tools.append(
            {
                "tool": spec.name,
                "available": result.returncode == 0 or bool(version),
                "version": version,
                "resolved_path": resolved,
                "guidance": "" if result.returncode == 0 else spec.missing_guidance,
            }
        )

    return {
        "os_name": os.name,
        "os_release": f"{platform.system()} {platform.release()}",
        "platform_tag": platform.platform(),
        "tools": tools,
    }
