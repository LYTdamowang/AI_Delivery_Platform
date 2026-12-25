"""独立 stdio MCP Server 入口（`python -m app.mcp.server`）。

仅暴露 10 个只读/结构化回传工具，运行时上下文通过受控环境变量注入。
优先使用官方 `FastMCP`；若环境未安装 `mcp` SDK，自动回退至内置零依赖
标准 JSON-RPC 2.0 over stdio 协议实现，确保在任意离线/受限环境可用。
"""

from __future__ import annotations

import inspect
import json
import os
import sys
from typing import Any, Callable

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.mcp.registry import McpRunContext, PlatformMcpTools

_TOOL_NAMES = (
    "get_document_toc",
    "read_document_section",
    "search_project_context",
    "get_current_task_contract",
    "query_applicable_policies",
    "report_clarifications",
    "register_task_trace",
    "submit_qa_verdict",
    "get_environment_capabilities",
    "get_latest_verification_failure",
)


def _load_context_from_env() -> McpRunContext:
    project_id = int(os.environ.get("MCP_PROJECT_ID", "0"))
    task_id_raw = os.environ.get("MCP_TASK_ID", "").strip()
    run_id_raw = os.environ.get("MCP_RUN_ID", "").strip()
    return McpRunContext(
        project_id=project_id,
        task_id=int(task_id_raw) if task_id_raw.isdigit() else None,
        run_id=int(run_id_raw) if run_id_raw.isdigit() else None,
        agent_role=os.environ.get("MCP_AGENT_ROLE", "developer").strip(),
        sandbox_mode=os.environ.get("MCP_SANDBOX_MODE", "workspace-write").strip(),
    )


def _tool_map(tools: PlatformMcpTools) -> dict[str, Callable[..., Any]]:
    return {name: getattr(tools, name) for name in _TOOL_NAMES}


class StdioJsonRpcMcpServer:
    """零依赖标准 JSON-RPC 2.0 MCP stdio 兼容服务端（initialize/tools/list/tools/call）。"""

    def __init__(self, tools: PlatformMcpTools, name: str = "platform-context-evidence") -> None:
        self.name = name
        self.tools = tools
        self._handlers = _tool_map(tools)

    def list_tools(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for tname, fn in self._handlers.items():
            doc = (inspect.getdoc(fn) or tname).strip()
            sig = inspect.signature(fn)
            props: dict[str, Any] = {}
            required: list[str] = []
            for pname, p in sig.parameters.items():
                props[pname] = {"type": "string" if p.annotation is str else "any"}
                if p.default is inspect.Parameter.empty:
                    required.append(pname)
            items.append(
                {
                    "name": tname,
                    "description": doc,
                    "inputSchema": {"type": "object", "properties": props, "required": required},
                }
            )
        return items

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        fn = self._handlers.get(name)
        if fn is None:
            raise KeyError(f"未知 MCP 工具: {name}")
        res = fn(**(arguments or {}))
        if inspect.isawaitable(res):
            return await res
        return res

    def _send(self, payload: dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def run(self, transport: str = "stdio") -> None:
        import asyncio

        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            mid = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params") or {}
            if method == "notifications/initialized":
                continue
            if method == "initialize":
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": self.name, "version": "2.0.0"},
                        },
                    }
                )
            elif method == "tools/list":
                self._send({"jsonrpc": "2.0", "id": mid, "result": {"tools": self.list_tools()}})
            elif method == "tools/call":
                try:
                    tname = str(params.get("name") or "")
                    targs = params.get("arguments") or {}
                    data = asyncio.run(self.call_tool(tname, targs))
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": mid,
                            "result": {
                                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                                "structuredContent": data,
                            },
                        }
                    )
                except Exception as exc:
                    self._send(
                        {
                            "jsonrpc": "2.0",
                            "id": mid,
                            "error": {"code": -32000, "message": str(exc)},
                        }
                    )
            elif mid is not None:
                self._send(
                    {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
                )


def create_mcp_server(ctx: McpRunContext | None = None) -> Any:
    """构建绑定到指定 AgentRun 上下文的 MCP 服务实例（优先 FastMCP，缺包回退零依赖实现）。"""
    resolved_ctx = ctx or _load_context_from_env()
    tools = PlatformMcpTools(resolved_ctx)
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        return StdioJsonRpcMcpServer(tools)

    mcp = FastMCP("platform-context-evidence")

    @mcp.tool()
    def get_document_toc(doc_id: str) -> dict[str, Any]:
        """获取平台从 Word/PDF/Excel/MD 预解析出的完整章节目录树。"""
        return tools.get_document_toc(doc_id)

    @mcp.tool()
    def read_document_section(
        doc_id: str,
        section_id: str,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        """按章节 ID 或行号范围无损拉取指定文档段落。"""
        return tools.read_document_section(doc_id, section_id, start_line, end_line)

    @mcp.tool()
    def search_project_context(query: str, scope: str = "all", limit: int = 10) -> dict[str, Any]:
        """在原始需求、规格书与五层规则库中检索关键词。"""
        return tools.search_project_context(query, scope, limit)

    @mcp.tool()
    def get_current_task_contract() -> dict[str, Any]:
        """获取当前子任务的边界契约（files_scope、AC 条款、打回意见）。"""
        return tools.get_current_task_contract()

    @mcp.tool()
    def query_applicable_policies(stack: str | None = None, topic: str | None = None) -> dict[str, Any]:
        """按技术栈/主题按需拉取五层 AI 约束规则并记录 SHA-256 指纹。"""
        return tools.query_applicable_policies(stack, topic)

    @mcp.tool()
    def report_clarifications(
        blocking_questions: list[dict[str, Any]],
        assumptions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """需求分析角色专用：结构化上报阻塞盲区与常规默认假设。"""
        return tools.report_clarifications(blocking_questions, assumptions)

    @mcp.tool()
    def register_task_trace(
        implemented_acs: list[str],
        decisions: list[str],
        test_refs: list[str],
        impacted_docs: list[str],
        summary: str,
    ) -> dict[str, Any]:
        """编码/修复角色专用：提交本步开发志结构化语义摘要。"""
        return tools.register_task_trace(implemented_acs, decisions, test_refs, impacted_docs, summary)

    @mcp.tool()
    def submit_qa_verdict(
        passed: bool,
        ac_audits: list[dict[str, Any]],
        defects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """独立只读 QA 审查角色专用：提交 AC 审计与缺陷结论。"""
        return tools.submit_qa_verdict(passed, ac_audits, defects)

    @mcp.tool()
    async def get_environment_capabilities() -> dict[str, Any]:
        """读取宿主机真实工具链版本与缺失降级提示。"""
        return await tools.get_environment_capabilities()

    @mcp.tool()
    def get_latest_verification_failure(component: str | None = None) -> dict[str, Any]:
        """读取平台最新独立验证失败的报错栈与断言摘要。"""
        return tools.get_latest_verification_failure(component)

    return mcp


def main() -> None:
    storage_manager.initialize()
    db_manager.bind(storage_manager.db_path)
    server = create_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
