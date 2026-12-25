"""执行器工厂与统一导出。"""

from app.executors.base import (
    AgentExecutor,
    CodexExecExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionStatus,
    MockExecutor,
)
from app.executors.codex_app_server import CodexAppServerExecutor


def get_executor(kind: str, *, cli_path: str = "codex") -> AgentExecutor:
    """按配置返回对应 AgentExecutor 实例。"""
    norm = (kind or "app_server").strip().lower()
    if norm == "app_server":
        return CodexAppServerExecutor(cli_path=cli_path)
    if norm == "exec":
        return CodexExecExecutor(cli_path=cli_path)
    if norm == "mock":
        return MockExecutor()
    raise ValueError(f"不支持的执行器类型: {kind}（支持 app_server / exec / mock）")


__all__ = [
    "AgentExecutor",
    "CodexAppServerExecutor",
    "CodexExecExecutor",
    "ExecutionRequest",
    "ExecutionResult",
    "ExecutionStatus",
    "MockExecutor",
    "get_executor",
]
