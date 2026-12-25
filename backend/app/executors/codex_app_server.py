"""受管生命周期 `codex app-server` 执行器（JSON-RPC 2.0 over stdio，FR-05 / P-03 / P-10 / P-14）。

相比旧版的三大核心升级：
1. 告别跨目录全局死锁单例：每次 execute() 通过 ProcessSupervisor（Job Object / Process Group）
   独立启动并在 finally 立即释放整个进程树与目录句柄（零 WinError 32）。
2. 智能分级审批：requestApproval 交由 SmartApprovalEngine 分流，沙箱常规命令自动放行，
   真高危请求持久化落库 ActionInboxItem 并同回合挂起恢复。
3. 协议级会话隔离与续跑：qa_reviewer 锁死 sandbox='read-only' + approvalPolicy='never'；
   传入 resume_thread_id 时调用 thread/resume（失败自动降级新 thread/start）。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.executors.base import ExecutionRequest, ExecutionResult, ExecutionStatus, is_quota_error
from app.services.process_supervisor import (
    ExecutableNotFoundError,
    ManagedProcess,
    process_supervisor,
    resolve_executable,
)
from app.services.run_logger import append_run_log
from app.services.smart_approval import smart_approval_engine
from app.utils.redact import redact_data, redact_text

_INSTALL_HINT = "未检测到 codex 可执行文件，请运行 `npm install -g @openai/codex` 后执行 `codex login`。"


def _fmt_exc(exc: BaseException) -> str:
    return str(exc).strip() or type(exc).__name__


class AppServerRPCError(RuntimeError):
    """JSON-RPC 2.0 错误响应。"""

    def __init__(self, code: int | str, message: str) -> None:
        super().__init__(f"RPC 错误 ({code}): {message}")
        self.code = code
        self.rpc_message = message


@dataclass
class _TurnBuffer:
    deltas: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    raw_events: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    rate_limits: dict[str, Any] | None = None
    done: asyncio.Future[dict[str, Any]] | None = None


class _AppServerSession:
    """绑定到单个 ManagedProcess 的双向 JSON-RPC 2.0 会话。"""

    def __init__(self, managed: ManagedProcess, req: ExecutionRequest, loop: asyncio.AbstractEventLoop) -> None:
        self.managed = managed
        self.req = req
        self.loop = loop
        self.buf = _TurnBuffer(done=loop.create_future())
        self._write_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._last_stderr: list[str] = []
        self.thread_id = ""
        self.turn_id = ""

        self._stdout_t = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_t = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_t.start()
        self._stderr_t.start()

    def _emit_both(self, kind: str, message: str, details: dict[str, Any]) -> None:
        if self.req.run_id > 0:
            append_run_log(self.req.project_id, self.req.run_id, "info", kind, message, details)
        if self.req.on_event:
            try:
                self.req.on_event(kind, message, redact_data(details))
            except Exception:  # noqa: BLE001
                pass

    def _write_json_sync(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            stdin = self.managed.proc.stdin
            if stdin is None or not self.managed.is_alive():
                raise ConnectionError("codex app-server 已退出")
            try:
                stdin.write(line)
                stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                raise ConnectionError(f"写入 app-server 失败: {_fmt_exc(exc)}") from exc

    async def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        rpc_id = self._next_id
        self._next_id += 1
        fut: asyncio.Future[Any] = self.loop.create_future()
        self._pending[rpc_id] = fut
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
        if params is not None:
            msg["params"] = params
        try:
            await asyncio.to_thread(self._write_json_sync, msg)
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(rpc_id, None)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        await asyncio.to_thread(self._write_json_sync, msg)

    async def _send_result(self, rpc_id: Any, result: dict[str, Any]) -> None:
        await asyncio.to_thread(self._write_json_sync, {"jsonrpc": "2.0", "id": rpc_id, "result": result})

    def _read_stderr(self) -> None:
        stderr = self.managed.proc.stderr
        if stderr is None:
            return
        try:
            for raw in stderr:
                line = raw.strip()
                if line:
                    self._last_stderr.append(redact_text(line))
                    if len(self._last_stderr) > 30:
                        self._last_stderr.pop(0)
        except (OSError, ValueError):
            pass

    def _read_stdout(self) -> None:
        stdout = self.managed.proc.stdout
        if stdout is not None:
            try:
                for raw in stdout:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        try:
                            self.loop.call_soon_threadsafe(self._dispatch, msg)
                        except RuntimeError:
                            return
            except (OSError, ValueError):
                pass
        try:
            self.loop.call_soon_threadsafe(self._on_eof)
        except RuntimeError:
            pass

    def _dispatch(self, msg: dict[str, Any]) -> None:
        if "id" in msg and ("result" in msg or "error" in msg):
            fut = self._pending.get(msg["id"])
            if fut is not None and not fut.done():
                if msg.get("error") is not None:
                    err = msg["error"] if isinstance(msg["error"], dict) else {"code": -1, "message": str(msg["error"])}
                    fut.set_exception(AppServerRPCError(err.get("code", -1), str(err.get("message", ""))))
                else:
                    fut.set_result(msg.get("result"))
        elif "id" in msg and "method" in msg:
            asyncio.create_task(self._handle_server_request(msg))
        elif "method" in msg:
            self._handle_notification(msg)

    def _on_eof(self) -> None:
        err = " | ".join(self._last_stderr[-3:]) if self._last_stderr else "进程已退出"
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(ConnectionError(f"codex app-server 连接中断: {err}"))
        if self.buf.done is not None and not self.buf.done.done():
            self.buf.done.set_result({"status": "failed", "error": f"codex app-server 提前退出: {err}"})

    async def _handle_server_request(self, msg: dict[str, Any]) -> None:
        rpc_id = msg["id"]
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if "requestApproval" in method or "approval" in method.lower():
            decision = await smart_approval_engine.evaluate_or_wait(
                project_id=self.req.project_id,
                task_id=self.req.task_id,
                run_id=self.req.run_id,
                worktree_path=self.req.worktree_path,
                sandbox_mode=self.req.sandbox_mode,
                method=method,
                params=params,
            )
            try:
                await self._send_result(rpc_id, {"decision": decision})
            except ConnectionError:
                pass
            return
        try:
            await self._send_result(rpc_id, {})
        except ConnectionError:
            pass

    def _handle_notification(self, msg: dict[str, Any]) -> None:
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        safe = redact_data({"method": method, "params": params})
        self.buf.raw_events.append(safe)

        if method == "account/rateLimits/updated":
            self.buf.rate_limits = safe["params"]
        elif method == "item/agentMessage/delta":
            delta = params.get("delta")
            if isinstance(delta, str):
                self.buf.deltas.append(delta)
        elif method == "item/started":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            it_type = str(item.get("type") or "")
            if it_type in ("command_execution", "commandExecution"):
                cmd = item.get("command") or ""
                cmd_s = " ".join(str(x) for x in cmd) if isinstance(cmd, list) else str(cmd)
                self._emit_both("command.started", f"执行命令: {cmd_s[:160]}", {"item": item})
        elif method == "item/completed":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            it_type = str(item.get("type") or "")
            if it_type in ("agent_message", "agentMessage"):
                txt = str(item.get("text") or "").strip()
                if txt:
                    self.buf.messages.append(txt)
                    self._emit_both("agent.message", txt[:200], {"text": txt})
            elif it_type in ("file_change", "fileChange"):
                for ch in item.get("changes") or ([item] if item.get("path") else []):
                    if isinstance(ch, dict) and ch.get("path"):
                        p = str(ch["path"])
                        if p not in self.buf.files_changed:
                            self.buf.files_changed.append(p)
                self._emit_both("file.changed", f"文件变更: {', '.join(self.buf.files_changed[-3:])}", {"item": item})
        elif method in ("thread/tokenUsage/updated", "tokenUsage/updated"):
            usage = params.get("tokenUsage") or params.get("usage") or {}
            if isinstance(usage, dict):
                src = usage.get("total") if isinstance(usage.get("total"), dict) else usage
                self.buf.input_tokens = int(src.get("inputTokens") or src.get("input_tokens") or self.buf.input_tokens)
                self.buf.output_tokens = int(src.get("outputTokens") or src.get("output_tokens") or self.buf.output_tokens)
        elif method == "turn/completed":
            turn = params.get("turn") if isinstance(params.get("turn"), dict) else params
            usage = turn.get("usage") if isinstance(turn.get("usage"), dict) else {}
            if usage:
                src = usage.get("total") if isinstance(usage.get("total"), dict) else usage
                self.buf.input_tokens = int(src.get("inputTokens") or src.get("input_tokens") or self.buf.input_tokens)
                self.buf.output_tokens = int(src.get("outputTokens") or src.get("output_tokens") or self.buf.output_tokens)
            if self.buf.done is not None and not self.buf.done.done():
                self.buf.done.set_result({"status": str(turn.get("status") or "completed"), "error": str(turn.get("error") or "")})


class CodexAppServerExecutor:
    """实现受管进程树生命周期的 `codex app-server` 执行器。"""

    def __init__(self, cli_path: str = "codex", server_command: list[str] | None = None) -> None:
        self.cli_path = cli_path
        self._server_command = server_command
        self._sessions: dict[int, _AppServerSession] = {}
        self._cancelled: set[int] = set()

    def _command(self) -> list[str]:
        if self._server_command is not None:
            return list(self._server_command)
        return [resolve_executable(self.cli_path), "app-server"]

    def _env_for(self, req: ExecutionRequest) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["MCP_PROJECT_ID"] = str(req.project_id)
        if req.task_id is not None:
            env["MCP_TASK_ID"] = str(req.task_id)
        env["MCP_RUN_ID"] = str(req.run_id)
        env["MCP_AGENT_ROLE"] = req.agent_role
        env["MCP_SANDBOX_MODE"] = req.sandbox_mode
        env["MCP_PYTHON"] = sys.executable
        return env

    async def read_rate_limits(self, cwd: str) -> dict[str, Any]:
        """短暂拉起 app-server 读取官方实时额度，读取完立即回收进程树。"""
        try:
            cmd = self._command()
        except ExecutableNotFoundError:
            return {"available": False, "message": _INSTALL_HINT, "data": None}
        dummy_req = ExecutionRequest(run_id=0, project_id=0, task_id=None, worktree_path=cwd, prompt="")
        managed = process_supervisor.spawn_managed(cmd, cwd=cwd, env=self._env_for(dummy_req), stdin_pipe=True)
        try:
            sess = _AppServerSession(managed, dummy_req, asyncio.get_running_loop())
            await sess.request("initialize", {"clientInfo": {"name": "ai-delivery-platform", "version": "2.0.0"}}, timeout=20.0)
            await sess.notify("initialized")
            data = await sess.request("account/rateLimits/read", {}, timeout=15.0)
            return {"available": True, "message": "", "data": redact_data(data)}
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "message": redact_text(_fmt_exc(exc)), "data": None}
        finally:
            process_supervisor.release(managed)

    async def execute(self, req: ExecutionRequest) -> ExecutionResult:
        """独立启动 app-server 执行回合，并在结束/取消/超时时 100% 释放整棵进程树。"""
        try:
            cmd = self._command()
        except ExecutableNotFoundError:
            return ExecutionResult(status=ExecutionStatus.FAILED, error_message=_INSTALL_HINT)

        Path(req.worktree_path).mkdir(parents=True, exist_ok=True)
        approval_policy = "never" if req.sandbox_mode == "read-only" else req.approval_policy
        managed = process_supervisor.spawn_managed(cmd, cwd=req.worktree_path, env=self._env_for(req), stdin_pipe=True)
        sess = _AppServerSession(managed, req, asyncio.get_running_loop())
        self._sessions[req.run_id] = sess

        try:
            await sess.request(
                "initialize",
                {"clientInfo": {"name": "ai-delivery-platform", "version": "2.0.0"}, "capabilities": {"experimentalApi": True}},
                timeout=30.0,
            )
            await sess.notify("initialized")

            thread_res = None
            if req.resume_thread_id:
                try:
                    thread_res = await sess.request(
                        "thread/resume",
                        {"threadId": req.resume_thread_id, "cwd": req.worktree_path, "approvalPolicy": approval_policy, "sandbox": req.sandbox_mode},
                    )
                except AppServerRPCError:
                    thread_res = None
            if thread_res is None:
                thread_res = await sess.request(
                    "thread/start",
                    {"cwd": req.worktree_path, "approvalPolicy": approval_policy, "sandbox": req.sandbox_mode},
                )
            thread_obj = thread_res.get("thread") if isinstance(thread_res, dict) else {}
            sess.thread_id = str((thread_obj or {}).get("id") or (thread_res or {}).get("threadId") or "")
            if not sess.thread_id:
                return ExecutionResult(status=ExecutionStatus.FAILED, error_message="codex app-server 未返回 threadId")

            turn_res = await sess.request(
                "turn/start",
                {"threadId": sess.thread_id, "input": [{"type": "text", "text": req.prompt}]},
            )
            turn_obj = turn_res.get("turn") if isinstance(turn_res, dict) else {}
            sess.turn_id = str((turn_obj or {}).get("id") or (turn_res or {}).get("turnId") or "")

            assert sess.buf.done is not None
            outcome = await asyncio.wait_for(sess.buf.done, timeout=req.timeout_seconds)
        except asyncio.TimeoutError:
            return ExecutionResult(
                status=ExecutionStatus.TIMEOUT,
                output=redact_text("\n".join(sess.buf.messages) or "".join(sess.buf.deltas)),
                thread_id=sess.thread_id or None, turn_id=sess.turn_id or None,
                files_changed=sess.buf.files_changed,
                input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens,
                error_message=f"codex app-server 执行超时（>{req.timeout_seconds}s）",
                raw_events=sess.buf.raw_events,
            )
        except Exception as exc:  # noqa: BLE001
            return ExecutionResult(
                status=ExecutionStatus.QUOTA_HIT if is_quota_error(_fmt_exc(exc)) else ExecutionStatus.FAILED,
                output=redact_text("\n".join(sess.buf.messages) or "".join(sess.buf.deltas)),
                thread_id=sess.thread_id or None, files_changed=sess.buf.files_changed,
                input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens,
                error_message=redact_text(_fmt_exc(exc)), raw_events=sess.buf.raw_events,
            )
        finally:
            self._sessions.pop(req.run_id, None)
            smart_approval_engine.cancel_for_run(req.run_id)
            process_supervisor.release(managed)

        output = redact_text("\n".join(sess.buf.messages) if sess.buf.messages else "".join(sess.buf.deltas))
        turn_status = str(outcome.get("status") or "completed").lower()
        err_msg = str(outcome.get("error") or "")

        if req.run_id in self._cancelled or turn_status == "interrupted":
            self._cancelled.discard(req.run_id)
            return ExecutionResult(status=ExecutionStatus.CANCELLED, output=output, thread_id=sess.thread_id, turn_id=sess.turn_id, error_message="已取消", raw_events=sess.buf.raw_events)
        if turn_status != "completed":
            st = ExecutionStatus.QUOTA_HIT if is_quota_error(err_msg + output) else ExecutionStatus.FAILED
            return ExecutionResult(status=st, output=output, thread_id=sess.thread_id, turn_id=sess.turn_id, files_changed=sess.buf.files_changed, input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens, error_message=redact_text(err_msg or turn_status), raw_events=sess.buf.raw_events)
        return ExecutionResult(
            status=ExecutionStatus.COMPLETED, output=output,
            thread_id=sess.thread_id, turn_id=sess.turn_id,
            files_changed=sess.buf.files_changed,
            input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens,
            raw_events=sess.buf.raw_events,
        )

    async def cancel(self, run_id: int) -> bool:
        self._cancelled.add(run_id)
        smart_approval_engine.cancel_for_run(run_id)
        sess = self._sessions.get(run_id)
        if sess is None:
            return False
        process_supervisor.release(sess.managed)
        return True
