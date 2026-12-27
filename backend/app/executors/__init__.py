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

# 共享实例，用于实时 turn/steer 与 turn/interrupt 定位活跃项目会话
shared_app_server_executor = CodexAppServerExecutor()


def get_executor(kind: str, *, cli_path: str = "codex") -> AgentExecutor:
    """按配置返回对应 AgentExecutor 实例。"""
    norm = (kind or "app_server").strip().lower()
    if norm == "app_server":
        if shared_app_server_executor.cli_path != cli_path:
            shared_app_server_executor.cli_path = cli_path
        return shared_app_server_executor
    if norm == "exec":
        return CodexExecExecutor(cli_path=cli_path)
    if norm == "mock":
        return MockExecutor()
    raise ValueError(f"不支持的执行器类型: {kind}（支持 app_server / exec）")


__all__ = [
    "AgentExecutor",
    "CodexAppServerExecutor",
    "CodexExecExecutor",
    "ExecutionRequest",
    "ExecutionResult",
    "ExecutionStatus",
    "MockExecutor",
    "get_executor",
    "shared_app_server_executor",
]
