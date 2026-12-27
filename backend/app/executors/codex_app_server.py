"""受管生命周期 `codex app-server` 执行器（JSON-RPC 2.0 over stdio，v2.1）。"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from app.executors.base import ExecutionRequest, ExecutionResult, ExecutionStatus, is_quota_error
from app.executors.codex_protocol import build_app_server_command_and_env
from app.executors.codex_session import AppServerRPCError, AppServerSession, fmt_exc
from app.services.process_supervisor import (
    ExecutableNotFoundError,
    ManagedProcess,
    process_supervisor,
    resolve_executable,
)
from app.services.smart_approval import smart_approval_engine
from app.utils.redact import redact_data, redact_text

_INSTALL_HINT = "未检测到 codex 可执行文件，请运行 `npm install -g @openai/codex` 后登录或配置自定义 API。"


class CodexAppServerExecutor:
    """实现受管进程树生命周期与实时交互的 `codex app-server` 执行器。"""

    def __init__(self, cli_path: str = "codex", server_command: list[str] | None = None) -> None:
        self.cli_path = cli_path
        self._server_command = server_command
        self._sessions: dict[int, AppServerSession] = {}
        self._project_sessions: dict[int, AppServerSession] = {}
        self._cancelled: set[int] = set()
        self._oauth_managed: ManagedProcess | None = None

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

    async def steer_project(self, project_id: int, instruction: str) -> bool:
        """向项目当前活跃 turn 实时下发 `turn/steer` 纠偏指令。"""
        sess = self._project_sessions.get(project_id)
        if sess is None or not sess.thread_id or not sess.turn_id:
            return False
        try:
            await sess.request(
                "turn/steer",
                {"threadId": sess.thread_id, "expectedTurnId": sess.turn_id, "input": [{"type": "text", "text": instruction}]},
                timeout=10.0,
            )
            sess._emit_both("user.message", instruction[:200], {"text": instruction, "steered": True})
            return True
        except Exception:  # noqa: BLE001
            return False

    async def interrupt_project(self, project_id: int) -> bool:
        sess = self._project_sessions.get(project_id)
        if sess is None:
            return False
        if sess.thread_id and sess.turn_id:
            try:
                await sess.request("turn/interrupt", {"threadId": sess.thread_id, "turnId": sess.turn_id}, timeout=5.0)
            except Exception:  # noqa: BLE001
                pass
        return await self.cancel(sess.req.run_id)

    async def start_chatgpt_oauth_login(self, cwd: str) -> dict[str, Any]:
        """启动 ChatGPT 官方 OAuth 登录并保持本地回调进程存活直至完成。"""
        if self._oauth_managed is not None:
            process_supervisor.release(self._oauth_managed)
            self._oauth_managed = None
        try:
            cmd = self._command()
        except ExecutableNotFoundError:
            return {"ok": False, "error": _INSTALL_HINT, "auth_url": "", "login_id": ""}
        dummy_req = ExecutionRequest(run_id=0, project_id=0, task_id=None, worktree_path=cwd, prompt="")
        managed = process_supervisor.spawn_managed(cmd, cwd=cwd, env=self._env_for(dummy_req), stdin_pipe=True)
        self._oauth_managed = managed
        try:
            loop = asyncio.get_running_loop()
            sess = AppServerSession(managed, dummy_req, loop)
            sess._login_done = loop.create_future()
            await sess.request("initialize", {"clientInfo": {"name": "ai-delivery-platform", "version": "2.1.0"}}, timeout=20.0)
            await sess.notify("initialized")
            res = await sess.request("account/login/start", {"type": "chatgpt"}, timeout=20.0)
            auth_url = str((res or {}).get("authUrl") or "")
            login_id = str((res or {}).get("loginId") or "")

            async def _reap_later() -> None:
                try:
                    await asyncio.wait_for(sess._login_done, timeout=300.0)
                except Exception:  # noqa: BLE001
                    pass
                finally:
                    if self._oauth_managed is managed:
                        self._oauth_managed = None
                    process_supervisor.release(managed)

            asyncio.create_task(_reap_later())
            return {"ok": bool(auth_url), "auth_url": auth_url, "login_id": login_id, "error": ""}
        except Exception as exc:  # noqa: BLE001
            self._oauth_managed = None
            process_supervisor.release(managed)
            return {"ok": False, "auth_url": "", "login_id": "", "error": redact_text(fmt_exc(exc))}

    async def logout_account(self, cwd: str) -> dict[str, Any]:
        if self._oauth_managed is not None:
            process_supervisor.release(self._oauth_managed)
            self._oauth_managed = None
        try:
            cmd = self._command()
        except ExecutableNotFoundError:
            return {"ok": False, "error": _INSTALL_HINT}
        dummy_req = ExecutionRequest(run_id=0, project_id=0, task_id=None, worktree_path=cwd, prompt="")
        managed = process_supervisor.spawn_managed(cmd, cwd=cwd, env=self._env_for(dummy_req), stdin_pipe=True)
        try:
            sess = AppServerSession(managed, dummy_req, asyncio.get_running_loop())
            await sess.request("initialize", {"clientInfo": {"name": "ai-delivery-platform", "version": "2.1.0"}}, timeout=20.0)
            await sess.notify("initialized")
            await sess.request("account/logout", {}, timeout=15.0)
            return {"ok": True, "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": redact_text(fmt_exc(exc))}
        finally:
            process_supervisor.release(managed)

    async def read_rate_limits(self, cwd: str) -> dict[str, Any]:
        try:
            cmd = self._command()
        except ExecutableNotFoundError:
            return {"available": False, "message": _INSTALL_HINT, "data": None}
        dummy_req = ExecutionRequest(run_id=0, project_id=0, task_id=None, worktree_path=cwd, prompt="")
        managed = process_supervisor.spawn_managed(cmd, cwd=cwd, env=self._env_for(dummy_req), stdin_pipe=True)
        try:
            sess = AppServerSession(managed, dummy_req, asyncio.get_running_loop())
            await sess.request("initialize", {"clientInfo": {"name": "ai-delivery-platform", "version": "2.1.0"}}, timeout=20.0)
            await sess.notify("initialized")
            data = await sess.request("account/rateLimits/read", {}, timeout=15.0)
            return {"available": True, "message": "", "data": redact_data(data)}
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "message": redact_text(fmt_exc(exc)), "data": None}
        finally:
            process_supervisor.release(managed)

    async def execute(self, req: ExecutionRequest) -> ExecutionResult:
        try:
            base_cmd = self._command()
        except ExecutableNotFoundError:
            return ExecutionResult(status=ExecutionStatus.FAILED, error_message=_INSTALL_HINT)

        Path(req.worktree_path).mkdir(parents=True, exist_ok=True)
        approval_policy = "never" if req.sandbox_mode == "read-only" else req.approval_policy
        cmd, env, eff_provider, eff_model = build_app_server_command_and_env(base_cmd, self._env_for(req), req)
        managed = process_supervisor.spawn_managed(cmd, cwd=req.worktree_path, env=env, stdin_pipe=True)
        sess = AppServerSession(managed, req, asyncio.get_running_loop())
        self._sessions[req.run_id] = sess
        if req.project_id > 0:
            self._project_sessions[req.project_id] = sess

        try:
            await sess.request("initialize", {"clientInfo": {"name": "ai-delivery-platform", "version": "2.1.0"}, "capabilities": {"experimentalApi": True}}, timeout=30.0)
            await sess.notify("initialized")
            thread_params: dict[str, Any] = {"cwd": req.worktree_path, "approvalPolicy": approval_policy, "sandbox": req.sandbox_mode}
            if eff_provider:
                thread_params["modelProvider"] = eff_provider
            if eff_model:
                thread_params["model"] = eff_model
            thread_res = None
            if req.resume_thread_id:
                try:
                    thread_res = await sess.request("thread/resume", {"threadId": req.resume_thread_id, **thread_params})
                except AppServerRPCError:
                    thread_res = None
            if thread_res is None:
                thread_res = await sess.request("thread/start", thread_params)
            thread_obj = thread_res.get("thread") if isinstance(thread_res, dict) else {}
            sess.thread_id = str((thread_obj or {}).get("id") or (thread_res or {}).get("threadId") or "")
            if not sess.thread_id:
                return ExecutionResult(status=ExecutionStatus.FAILED, error_message="codex app-server 未返回 threadId")
            turn_res = await sess.request("turn/start", {"threadId": sess.thread_id, "input": [{"type": "text", "text": req.prompt}]})
            turn_obj = turn_res.get("turn") if isinstance(turn_res, dict) else {}
            sess.turn_id = str((turn_obj or {}).get("id") or (turn_res or {}).get("turnId") or "")
            assert sess.buf.done is not None
            outcome = await asyncio.wait_for(sess.buf.done, timeout=req.timeout_seconds)
        except asyncio.TimeoutError:
            return ExecutionResult(status=ExecutionStatus.TIMEOUT, output=redact_text("\n".join(sess.buf.messages) or "".join(sess.buf.deltas)), thread_id=sess.thread_id or None, turn_id=sess.turn_id or None, files_changed=sess.buf.files_changed, input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens, error_message=f"codex app-server 执行超时（>{req.timeout_seconds}s）", raw_events=sess.buf.raw_events)
        except Exception as exc:  # noqa: BLE001
            return ExecutionResult(status=ExecutionStatus.QUOTA_HIT if is_quota_error(fmt_exc(exc)) else ExecutionStatus.FAILED, output=redact_text("\n".join(sess.buf.messages) or "".join(sess.buf.deltas)), thread_id=sess.thread_id or None, files_changed=sess.buf.files_changed, input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens, error_message=redact_text(fmt_exc(exc)), raw_events=sess.buf.raw_events)
        finally:
            sess.coalescer.flush_all()
            self._sessions.pop(req.run_id, None)
            if self._project_sessions.get(req.project_id) is sess:
                self._project_sessions.pop(req.project_id, None)
            smart_approval_engine.cancel_for_run(req.run_id)
            process_supervisor.release(managed)

        output = redact_text("\n".join(sess.buf.messages) if sess.buf.messages else "".join(sess.buf.deltas))
        turn_status, err_msg = str(outcome.get("status") or "completed").lower(), str(outcome.get("error") or "")
        if req.run_id in self._cancelled or turn_status == "interrupted":
            self._cancelled.discard(req.run_id)
            return ExecutionResult(status=ExecutionStatus.CANCELLED, output=output, thread_id=sess.thread_id, turn_id=sess.turn_id, error_message="已取消", raw_events=sess.buf.raw_events)
        if turn_status != "completed":
            st = ExecutionStatus.QUOTA_HIT if is_quota_error(err_msg + output) else ExecutionStatus.FAILED
            return ExecutionResult(status=st, output=output, thread_id=sess.thread_id, turn_id=sess.turn_id, files_changed=sess.buf.files_changed, input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens, error_message=redact_text(err_msg or turn_status), raw_events=sess.buf.raw_events)
        return ExecutionResult(status=ExecutionStatus.COMPLETED, output=output, thread_id=sess.thread_id, turn_id=sess.turn_id, files_changed=sess.buf.files_changed, input_tokens=sess.buf.input_tokens, output_tokens=sess.buf.output_tokens, raw_events=sess.buf.raw_events)

    async def cancel(self, run_id: int) -> bool:
        self._cancelled.add(run_id)
        smart_approval_engine.cancel_for_run(run_id)
        sess = self._sessions.get(run_id)
        if sess is None:
            return False
        process_supervisor.release(sess.managed)
        return True
