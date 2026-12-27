"""Codex App Server 双向 JSON-RPC 2.0 会话封装（v2.1）。"""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from app.executors.base import ExecutionRequest
from app.executors.codex_protocol import (
    DeltaCoalescer,
    format_command_text,
    format_file_changes,
    parse_usage_dict,
)
from app.services.process_supervisor import ManagedProcess
from app.services.run_logger import append_run_log
from app.services.smart_approval import smart_approval_engine
from app.utils.redact import redact_data, redact_text


def fmt_exc(exc: BaseException) -> str:
    return str(exc).strip() or type(exc).__name__


class AppServerRPCError(RuntimeError):
    """JSON-RPC 2.0 错误响应。"""

    def __init__(self, code: int | str, message: str) -> None:
        super().__init__(f"RPC 错误 ({code}): {message}")
        self.code = code
        self.rpc_message = message


@dataclass
class TurnBuffer:
    deltas: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    raw_events: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    rate_limits: dict[str, Any] | None = None
    done: asyncio.Future[dict[str, Any]] | None = None


class AppServerSession:
    """绑定到单个 ManagedProcess 的双向 JSON-RPC 2.0 会话。"""

    def __init__(self, managed: ManagedProcess, req: ExecutionRequest, loop: asyncio.AbstractEventLoop) -> None:
        self.managed = managed
        self.req = req
        self.loop = loop
        self.buf = TurnBuffer(done=loop.create_future())
        self.coalescer = DeltaCoalescer(loop, self._emit_ephemeral)
        self._write_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._last_stderr: list[str] = []
        self.thread_id = ""
        self.turn_id = ""
        self._login_done: asyncio.Future[dict[str, Any]] | None = None

        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _emit_ephemeral(self, kind: str, message: str, details: dict[str, Any]) -> None:
        if self.req.on_event:
            try:
                self.req.on_event(kind, message, redact_data(details))
            except Exception:  # noqa: BLE001
                pass

    def _emit_both(self, kind: str, message: str, details: dict[str, Any]) -> None:
        self.coalescer.flush_all()
        if self.req.run_id > 0:
            append_run_log(self.req.project_id, self.req.run_id, "info", kind, message, details)
        self._emit_ephemeral(kind, message, details)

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
                raise ConnectionError(f"写入 app-server 失败: {fmt_exc(exc)}") from exc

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
        self.coalescer.flush_all()
        err = " | ".join(self._last_stderr[-3:]) if self._last_stderr else "进程已退出"
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(ConnectionError(f"codex app-server 连接中断: {err}"))
        if self.buf.done is not None and not self.buf.done.done():
            self.buf.done.set_result({"status": "failed", "error": f"codex app-server 提前退出: {err}"})
        if self._login_done is not None and not self._login_done.done():
            self._login_done.set_result({"success": False, "error": err})

    async def _handle_server_request(self, msg: dict[str, Any]) -> None:
        rpc_id, method = msg["id"], str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if method == "item/tool/requestUserInput":
            answers = await smart_approval_engine.evaluate_or_wait_user_input(
                project_id=self.req.project_id,
                task_id=self.req.task_id,
                run_id=self.req.run_id,
                params=params,
            )
            try:
                await self._send_result(rpc_id, {"answers": answers})
            except ConnectionError:
                pass
            return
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
        item_id = str(params.get("itemId") or "")

        if method == "account/rateLimits/updated":
            self.buf.rate_limits = safe["params"]
        elif method == "account/login/completed" and self._login_done and not self._login_done.done():
            self._login_done.set_result(safe["params"])
        elif method == "item/agentMessage/delta":
            delta = params.get("delta")
            if isinstance(delta, str):
                self.buf.deltas.append(delta)
                self.coalescer.push("agent_message", item_id, delta)
        elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            delta = params.get("delta")
            if isinstance(delta, str):
                self.coalescer.push("reasoning", item_id, delta)
        elif method == "item/commandExecution/outputDelta":
            delta = params.get("delta")
            if isinstance(delta, str):
                self.coalescer.push("command_output", item_id, delta)
        elif method == "item/started":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            it_type = str(item.get("type") or "")
            if it_type in ("command_execution", "commandExecution"):
                self._emit_both("command.started", f"执行命令: {format_command_text(item)[:180]}", {"item": item})
            elif it_type in ("mcp_tool_call", "mcpToolCall"):
                self._emit_both("mcp.started", f"调用工具: {item.get('tool') or item.get('name') or 'mcp'}", {"item": item})
        elif method == "item/completed":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            it_type = str(item.get("type") or "")
            if it_type in ("agent_message", "agentMessage"):
                txt = str(item.get("text") or "").strip()
                if txt:
                    self.buf.messages.append(txt)
                    self._emit_both("agent.message", txt[:200], {"text": txt, "item_id": item.get("id") or ""})
            elif it_type == "reasoning":
                summary = item.get("summary") or item.get("text") or ""
                txt = "\n".join(str(x) for x in summary) if isinstance(summary, list) else str(summary)
                if txt.strip():
                    self._emit_both("reasoning.completed", txt[:200], {"text": txt.strip(), "item_id": item.get("id") or ""})
            elif it_type in ("command_execution", "commandExecution"):
                self._emit_both("command.completed", f"命令完成 ({item.get('exitCode', '?')}): {format_command_text(item)[:160]}", {"item": item})
            elif it_type in ("mcp_tool_call", "mcpToolCall"):
                self._emit_both("mcp.completed", f"工具完成: {item.get('tool') or item.get('name') or 'mcp'}", {"item": item})
            elif it_type in ("file_change", "fileChange"):
                paths = format_file_changes(item)
                for p in paths:
                    if p not in self.buf.files_changed:
                        self.buf.files_changed.append(p)
                self._emit_both("file.changed", f"文件变更: {', '.join(paths[-5:])}", {"item": item, "paths": paths})
        elif method in ("thread/tokenUsage/updated", "tokenUsage/updated"):
            usage = params.get("tokenUsage") or params.get("usage") or {}
            if isinstance(usage, dict):
                inp, out = parse_usage_dict(usage)
                self.buf.input_tokens = inp or self.buf.input_tokens
                self.buf.output_tokens = out or self.buf.output_tokens
        elif method == "turn/completed":
            self.coalescer.flush_all()
            turn = params.get("turn") if isinstance(params.get("turn"), dict) else params
            usage = turn.get("usage") if isinstance(turn.get("usage"), dict) else {}
            if usage:
                inp, out = parse_usage_dict(usage)
                self.buf.input_tokens = inp or self.buf.input_tokens
                self.buf.output_tokens = out or self.buf.output_tokens
            if self.buf.done is not None and not self.buf.done.done():
                self.buf.done.set_result({"status": str(turn.get("status") or "completed"), "error": str(turn.get("error") or "")})
