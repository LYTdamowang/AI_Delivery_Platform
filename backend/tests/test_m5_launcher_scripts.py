"""跨平台一键启动器与停止器安全性、编码与语法契约测试（v2.0.3）。"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WINDOWS_SCRIPTS = [
    REPO_ROOT / "start-platform.bat",
    REPO_ROOT / "stop-platform.bat",
    REPO_ROOT / "scripts" / "platform.ps1",
]
POSIX_SCRIPT = REPO_ROOT / "scripts" / "platform.sh"

DANGEROUS_KILL_PATTERNS = [
    re.compile(r"taskkill(?:\.exe)?\s+[^\n]*/im\s+['\"]?(?:python|node)", re.IGNORECASE),
    re.compile(r"Stop-Process\s+[^\n]*-Name\s+['\"]?(?:python|node)", re.IGNORECASE),
    re.compile(r"pkill\s+[^\n]*(?:python|node)", re.IGNORECASE),
]


def test_launcher_scripts_exist() -> None:
    """确认所有启停入口脚本均存在且非空。"""
    for script in [*WINDOWS_SCRIPTS, POSIX_SCRIPT]:
        assert script.is_file(), f"缺少启动器脚本: {script}"
        assert script.stat().st_size > 100, f"启动器脚本内容异常偏短: {script}"


def test_windows_scripts_are_pure_ascii() -> None:
    """防止 Windows CP936 编码环境下 .bat 与无 BOM .ps1 出现中文乱码或解析报错。"""
    for script in WINDOWS_SCRIPTS:
        raw = script.read_text(encoding="utf-8")
        raw.encode("ascii")


def test_posix_script_uses_lf_line_endings() -> None:
    """确认 POSIX 脚本使用 LF 行尾，避免 macOS/Linux 执行报 \\r 错误。"""
    raw_bytes = POSIX_SCRIPT.read_bytes()
    assert b"\r" not in raw_bytes
    assert raw_bytes.startswith(b"#!/usr/bin/env bash\n")


def test_no_global_python_or_node_kill_antipatterns() -> None:
    """确保停止器仅按记录 PID 与 18900/18901 端口精准清理，绝不误杀全局 python/node。"""
    for script in [*WINDOWS_SCRIPTS, POSIX_SCRIPT]:
        text = script.read_text(encoding="utf-8")
        for pat in DANGEROUS_KILL_PATTERNS:
            assert not pat.search(text), f"检测到危险的全局进程强杀模式 ({pat.pattern}) in {script}"


def test_launcher_isolates_runtime_state_outside_repo() -> None:
    """确认启动器将 PID 与日志隔离在平台源码仓库外，避免污染 git status。"""
    ps1_text = (REPO_ROOT / "scripts" / "platform.ps1").read_text(encoding="utf-8")
    sh_text = POSIX_SCRIPT.read_text(encoding="utf-8")
    assert "LOCALAPPDATA" in ps1_text
    assert "AIDeliveryPlatform\\launcher" in ps1_text
    assert ".ai-delivery-platform/launcher" in sh_text


def test_powershell_launcher_parses_cleanly() -> None:
    """在 Windows 上调用 PowerShell Parser 校验 scripts/platform.ps1 零语法错误。"""
    if sys.platform != "win32":
        return
    ps1_path = str(REPO_ROOT / "scripts" / "platform.ps1").replace("'", "''")
    cmd = (
        "$errors = $null; "
        "$tokens = $null; "
        f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1_path}', [ref]$tokens, [ref]$errors); "
        "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Error $_.Message }; exit 1 }"
    )
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", cmd],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, f"PowerShell 语法解析失败:\n{res.stderr}\n{res.stdout}"
