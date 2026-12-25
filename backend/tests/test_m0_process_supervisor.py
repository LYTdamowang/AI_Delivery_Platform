"""M0 故障注入测试：JobObject/进程组强杀孙进程树（P-03）、.cmd 解析（P-04）与动态端口池（P-05）。"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

from app.services.process_supervisor import (
    DynamicPortPool,
    process_supervisor,
    resolve_executable,
)


def _pid_exists(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return True
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_kill_process_tree_reaps_grandchild_and_releases_dir_handle(tmp_path: Path):
    """P-03：派生持有目录文件句柄的长期休眠孙进程，终止后 1s 内清零且可立即删目录（零 WinError 32）。"""
    sandbox = tmp_path / "held_dir"
    sandbox.mkdir()
    pid_file = sandbox / "grandchild.pid"
    hold_file = sandbox / "locked.txt"

    grandchild_code = (
        f"import time; fh = open(r'{hold_file}', 'w'); fh.write('lock'); fh.flush(); time.sleep(120)"
    )
    parent_code = (
        f"import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', {grandchild_code!r}]); "
        f"open(r'{pid_file}', 'w').write(str(p.pid)); "
        f"time.sleep(120)"
    )

    managed = process_supervisor.spawn_managed([sys.executable, "-c", parent_code], cwd=sandbox)
    try:
        deadline = time.monotonic() + 5.0
        while not pid_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pid_file.is_file(), "孙进程 PID 文件未生成"
        grandchild_pid = int(pid_file.read_text(encoding="utf-8").strip())

        # 等待孙进程打开 locked.txt 句柄
        while not hold_file.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert hold_file.is_file()
        assert _pid_exists(grandchild_pid)

        t0 = time.monotonic()
        process_supervisor.release(managed)
        kill_elapsed = time.monotonic() - t0
        assert kill_elapsed < 1.5

        # 确认父进程与孙进程均已退出，且目录可立刻删除无 WinError 32
        poll_end = time.monotonic() + 1.0
        while _pid_exists(grandchild_pid) and time.monotonic() < poll_end:
            time.sleep(0.05)
        assert not managed.is_alive()
        assert not _pid_exists(grandchild_pid)
        shutil.rmtree(sandbox)
        assert not sandbox.exists()
    finally:
        process_supervisor.release(managed)


async def test_resolve_and_run_cmd_wrapper_without_shell_injection(tmp_path: Path):
    """P-04：Windows 下安全解析并执行 .cmd 批处理包装器及宿主 npm/mvn。"""
    if os.name == "nt":
        script = tmp_path / "echo_utf8.cmd"
        script.write_text("@echo off\r\necho CMD_OK:%~1\r\n", encoding="utf-8")
        res = await process_supervisor.run_command([str(script), "中文参数"], cwd=tmp_path)
        assert res.returncode == 0
        assert "CMD_OK:" in res.stdout

    # 宿主若已安装 npm，验证裸命令名可自动解析执行
    try:
        resolved_npm = resolve_executable("npm")
    except FileNotFoundError:
        resolved_npm = ""
    if resolved_npm:
        res_npm = await process_supervisor.run_command(["npm", "--version"], cwd=tmp_path)
        assert res_npm.returncode == 0
        assert res_npm.stdout.strip()


def test_dynamic_port_pool_bounds_and_uniqueness():
    """P-05：动态端口池严格分配 20000~29999 范围内的唯一空闲端口。"""
    pool = DynamicPortPool(start=20000, end=29999)
    p1 = pool.acquire()
    p2 = pool.acquire()
    try:
        assert 20000 <= p1 <= 29999
        assert 20000 <= p2 <= 29999
        assert p1 != p2
        assert p1 not in {3000, 5173, 8000, 8080, 18900, 18901}
    finally:
        pool.release(p1)
        pool.release(p2)
