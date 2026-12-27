"""AgentExecutor 抽象、执行请求/结果模型与 Mock / CodexExec 备选执行器（FR-05）。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol

from app.services.process_supervisor import (
    ExecutableNotFoundError,
    process_supervisor,
    resolve_executable,
)
from app.utils.redact import redact_data, redact_text

QUOTA_PATTERNS = (
    "usage limit",
    "rate limit",
    "quota",
    "too many requests",
    "limit reached",
    "429",
)


def is_quota_error(text: str) -> bool:
    """判断错误文本是否属于账号额度或速率限制（QUOTA_HIT）。"""
    lower = (text or "").lower()
    return any(p in lower for p in QUOTA_PATTERNS)


class ExecutionStatus(str, Enum):
    """单次 AgentRun 执行结果枚举。"""

    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    QUOTA_HIT = "quota_hit"
    CANCELLED = "cancelled"


@dataclass
class ExecutionRequest:
    """一次 AgentRun 的完整受控执行请求。"""

    run_id: int
    project_id: int
    task_id: int | None
    worktree_path: str
    prompt: str
    agent_role: str = "developer"
    sandbox_mode: str = "workspace-write"  # workspace-write | read-only
    approval_policy: str = "on-request"
    resume_thread_id: str | None = None
    connection_mode: str = "chatgpt_oauth"  # chatgpt_oauth | custom_api
    model_provider: str | None = None
    model: str | None = None
    custom_provider_config: dict[str, Any] | None = None
    timeout_seconds: float = 1800.0
    on_event: Callable[[str, str, dict[str, Any]], None] | None = None


@dataclass
class ExecutionResult:
    """单次 AgentRun 的结构化执行结果。"""

    status: ExecutionStatus
    output: str = ""
    thread_id: str | None = None
    turn_id: str | None = None
    files_changed: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    error_message: str = ""
    raw_events: list[dict[str, Any]] = field(default_factory=list)


class AgentExecutor(Protocol):
    """统一执行器协议：业务层仅依赖该接口。"""

    async def execute(self, req: ExecutionRequest) -> ExecutionResult:
        ...

    async def cancel(self, run_id: int) -> bool:
        ...


class MockExecutor:
    """离线测试与快速演练执行器（零外部网络与额度消耗）。"""

    async def execute(self, req: ExecutionRequest) -> ExecutionResult:
        msg = f"[MockExecutor:{req.agent_role}] 已完成模拟执行（sandbox={req.sandbox_mode}）"
        if req.on_event:
            req.on_event("agent.message", msg, {"sandbox_mode": req.sandbox_mode})
        return ExecutionResult(
            status=ExecutionStatus.COMPLETED,
            output=msg,
            thread_id=req.resume_thread_id or f"mock-thread-{req.run_id}",
            turn_id=f"mock-turn-{req.run_id}",
            input_tokens=120,
            output_tokens=60,
        )

    async def cancel(self, run_id: int) -> bool:
        return True


class CodexExecExecutor:
    """备选无状态 CLI 执行器（codex exec --json，不支持中途动态审批）。"""

    def __init__(self, cli_path: str = "codex") -> None:
        self.cli_path = cli_path

    async def execute(self, req: ExecutionRequest) -> ExecutionResult:
        try:
            resolve_executable(self.cli_path)
        except ExecutableNotFoundError as exc:
            return ExecutionResult(status=ExecutionStatus.FAILED, error_message=str(exc))

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        argv = [
            self.cli_path,
            "exec",
            "--json",
            "--sandbox",
            req.sandbox_mode,
            "--cd",
            req.worktree_path,
            "--skip-git-repo-check",
        ]
        if req.custom_provider_config:
            prof = req.custom_provider_config
            env["AI_DELIVERY_CUSTOM_API_KEY"] = str(prof.get("api_key") or "")
            q = json.dumps
            argv.extend([
                "-c", 'model_provider="platform_custom"',
                "-c", f'model_providers.platform_custom.name={q(str(prof.get("name") or "Custom"))}',
                "-c", f'model_providers.platform_custom.base_url={q(str(prof.get("base_url") or ""))}',
                "-c", 'model_providers.platform_custom.env_key="AI_DELIVERY_CUSTOM_API_KEY"',
                "-c", 'model_providers.platform_custom.wire_api="responses"',
            ])
        elif req.model_provider:
            argv.extend(["-c", f'model_provider="{req.model_provider}"'])
        if req.model:
            argv.extend(["-m", req.model])
        argv.append(req.prompt)
        res = await process_supervisor.run_command(
            argv, cwd=req.worktree_path, env=env, timeout=req.timeout_seconds
        )
        raw_events: list[dict[str, Any]] = []
        messages: list[str] = []
        thread_id = req.resume_thread_id
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            raw_events.append(redact_data(ev))
            if ev.get("type") == "thread.started" and ev.get("thread_id"):
                thread_id = str(ev["thread_id"])
            item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
            if ev.get("type") == "item.completed" and item.get("type") == "agent_message":
                txt = str(item.get("text") or "").strip()
                if txt:
                    messages.append(txt)

        output = redact_text("\n".join(messages))
        if res.timed_out:
            return ExecutionResult(
                status=ExecutionStatus.TIMEOUT,
                output=output,
                thread_id=thread_id,
                error_message="codex exec 执行超时",
                raw_events=raw_events,
            )
        if res.returncode != 0:
            err = redact_text(res.stderr.strip() or output or f"exit={res.returncode}")
            status = ExecutionStatus.QUOTA_HIT if is_quota_error(err) else ExecutionStatus.FAILED
            return ExecutionResult(
                status=status,
                output=output,
                thread_id=thread_id,
                error_message=err,
                raw_events=raw_events,
            )
        return ExecutionResult(
            status=ExecutionStatus.COMPLETED,
            output=output,
            thread_id=thread_id,
            raw_events=raw_events,
        )

    async def cancel(self, run_id: int) -> bool:
        return False
