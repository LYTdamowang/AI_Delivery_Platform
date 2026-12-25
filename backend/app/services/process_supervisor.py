"""跨平台进程树托管、.cmd 解析器与动态端口池（P-03 / P-04 / P-05）。

关键能力：
1. resolve_executable(): 统一通过 shutil.which 解析可执行文件完整路径，兼容 Windows .cmd/.bat。
2. Windows 64-bit Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) / POSIX Process Group:
   任务结束、超时或取消时内核级强杀整棵子孙进程树，彻底根治 WinError 32 与孤儿端口泄漏。
3. DynamicPortPool: 严格在 20000~29999 范围内分配空闲本地端口，避开平台与客户常用默认端口。
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from app.core.config import settings

if os.name == "nt":
    from ctypes import wintypes

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
    ]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE


class ExecutableNotFoundError(FileNotFoundError):
    """未找到目标可执行文件。"""


@dataclass
class CommandResult:
    """受管命令执行结果。"""

    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_seconds: float = 0.0


def resolve_executable(executable: str) -> str:
    """跨平台解析可执行文件完整路径（兼容 Windows .cmd/.bat，P-04）。"""
    raw = executable.strip()
    if not raw:
        raise ExecutableNotFoundError("可执行文件名不能为空")
    found = shutil.which(raw)
    if found:
        return str(Path(found).resolve())
    candidate = Path(raw)
    if candidate.is_file():
        return str(candidate.resolve())
    raise ExecutableNotFoundError(f"未在 PATH 中找到可执行文件: {executable}")


def build_safe_argv(argv: list[str]) -> list[str]:
    """解析首元素并在 Windows 上安全包装 .cmd/.bat，全程禁止自由字符串 shell 拼接。"""
    if not argv:
        raise ValueError("argv 不能为空")
    resolved = resolve_executable(argv[0])
    args = [resolved, *argv[1:]]
    if os.name == "nt" and resolved.lower().endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec, "/d", "/s", "/c", resolved, *argv[1:]]
    return args


class _WinJobObject:
    """Windows 64 位 Job Object 进程树托管器（P-03）。"""

    def __init__(self) -> None:
        self._handle: int | None = None
        handle = _k32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW 失败")
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _k32.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = ctypes.get_last_error()
            _k32.CloseHandle(handle)
            raise OSError(err, "SetInformationJobObject 失败")
        self._handle = handle

    def assign(self, proc: subprocess.Popen) -> bool:
        """将新创建的 Popen 进程及其未来所有子孙进程绑定进当前 Job。"""
        if not self._handle:
            return False
        raw_handle = getattr(proc, "_handle", None)
        owned_handle = None
        try:
            target = int(raw_handle) if raw_handle else 0
            if not target:
                owned_handle = _k32.OpenProcess(
                    _PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, proc.pid
                )
                target = int(owned_handle) if owned_handle else 0
            if not target:
                return False
            return bool(_k32.AssignProcessToJobObject(self._handle, target))
        finally:
            if owned_handle:
                _k32.CloseHandle(owned_handle)

    def terminate(self) -> None:
        """终止整个 Job 内的所有进程并关闭句柄。"""
        handle = self._handle
        self._handle = None
        if handle:
            try:
                _k32.TerminateJobObject(handle, 1)
            finally:
                _k32.CloseHandle(handle)


class ManagedProcess:
    """绑定在 OS 进程树容器中的单个受管进程。"""

    def __init__(self, proc: subprocess.Popen, job: object | None, argv: list[str]) -> None:
        self.proc = proc
        self._job = job
        self.argv = argv
        self._closed = False
        self._lock = threading.Lock()

    @property
    def pid(self) -> int:
        return self.proc.pid

    def is_alive(self) -> bool:
        return self.proc.poll() is None

    def terminate_tree(self) -> None:
        """强制收割父进程及全部子孙进程，释放文件句柄与端口。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if os.name == "nt":
            if isinstance(self._job, _WinJobObject):
                self._job.terminate()
            if self.proc.poll() is None:
                try:
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(self.proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        else:
            if self.proc.poll() is None:
                try:
                    os.killpg(self.proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self.proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(self.proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        try:
            self.proc.wait(timeout=3.0)
        except (subprocess.TimeoutExpired, OSError):
            pass


class ProcessSupervisor:
    """统一管理全部外部子进程生命周期。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[int, ManagedProcess] = {}

    @property
    def active_count(self) -> int:
        with self._lock:
            return sum(1 for mp in self._active.values() if mp.is_alive())

    def spawn_managed(
        self,
        argv: list[str],
        cwd: str | Path,
        *,
        env: Mapping[str, str] | None = None,
        stdin_pipe: bool = False,
    ) -> ManagedProcess:
        """启动绑定在 Job Object / 进程组中的受管进程。"""
        safe_argv = build_safe_argv(argv)
        run_env = dict(os.environ if env is None else env)
        kwargs: dict = {
            "cwd": str(cwd),
            "env": run_env,
            "stdin": subprocess.PIPE if stdin_pipe else subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "shell": False,
        }
        job: object | None = None
        if os.name == "nt":
            job = _WinJobObject()
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        proc = subprocess.Popen(safe_argv, **kwargs)
        if os.name == "nt" and isinstance(job, _WinJobObject):
            assigned = job.assign(proc)
            if not assigned:
                # 极少数嵌套 Job 策略限制时回退 taskkill /T
                job.terminate()
                job = None

        managed = ManagedProcess(proc=proc, job=job, argv=safe_argv)
        with self._lock:
            self._active[proc.pid] = managed
        return managed

    def release(self, managed: ManagedProcess) -> None:
        """确保整棵进程树清理完毕并从活跃注册表移除。"""
        try:
            managed.terminate_tree()
        finally:
            with self._lock:
                self._active.pop(managed.pid, None)

    def _run_sync(
        self,
        argv: list[str],
        cwd: str | Path,
        env: Mapping[str, str] | None,
        timeout: float,
    ) -> CommandResult:
        started = time.monotonic()
        managed = self.spawn_managed(argv, cwd, env=env)
        timed_out = False
        stdout = ""
        stderr = ""
        try:
            stdout, stderr = managed.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            managed.terminate_tree()
            try:
                stdout, stderr = managed.proc.communicate(timeout=2.0)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
        finally:
            self.release(managed)
        return CommandResult(
            argv=managed.argv,
            returncode=124 if timed_out else (managed.proc.returncode or 0),
            stdout=stdout or "",
            stderr=stderr or "",
            timed_out=timed_out,
            duration_seconds=round(time.monotonic() - started, 3),
        )

    async def run_command(
        self,
        argv: list[str],
        cwd: str | Path,
        *,
        env: Mapping[str, str] | None = None,
        timeout: float = 300.0,
    ) -> CommandResult:
        """异步执行受管命令（兼容 Windows SelectorEventLoop 与超时强杀树）。"""
        return await asyncio.to_thread(self._run_sync, argv, cwd, env, timeout)

    def shutdown_all(self) -> int:
        """停机时强杀所有仍在运行的受管进程树。"""
        with self._lock:
            items = list(self._active.values())
            self._active.clear()
        for mp in items:
            mp.terminate_tree()
        return len(items)


class DynamicPortPool:
    """在 20000~29999 范围分配空闲 TCP 端口，避开平台与客户常用端口（P-05）。"""

    def __init__(self, start: int | None = None, end: int | None = None) -> None:
        self.start = start if start is not None else settings.preview_port_start
        self.end = end if end is not None else settings.preview_port_end
        self._lock = threading.Lock()
        self._leased: set[int] = set()

    def acquire(self) -> int:
        """租用一个当前真实未被占用的空闲端口。"""
        with self._lock:
            for port in range(self.start, self.end + 1):
                if port in self._leased:
                    continue
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    try:
                        sock.bind(("127.0.0.1", port))
                    except OSError:
                        continue
                self._leased.add(port)
                return port
        raise RuntimeError(f"动态端口池耗尽（范围 {self.start}..{self.end}）")

    def release(self, port: int) -> None:
        """归还租用端口。"""
        with self._lock:
            self._leased.discard(port)


process_supervisor = ProcessSupervisor()
port_pool = DynamicPortPool()
