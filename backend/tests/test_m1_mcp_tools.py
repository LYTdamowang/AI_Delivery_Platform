"""M1 测试：内置 10 工具 Platform Context MCP 权限边界、规则指纹与收件箱联动。"""

from __future__ import annotations

import hashlib

import pytest

from app.core.database import db_manager
from app.mcp.registry import McpRunContext, PlatformMcpTools
from app.models import ActionInboxItem, AgentRun, Policy, Project, Task, VerificationRun
from app.services.document_ingestor import ingest_requirement_text


async def test_all_10_mcp_tools_and_strict_role_isolation(isolated_env):
    with db_manager.session() as db:
        proj = Project(name="MCP Demo", slug="mcp-demo", repo_rel_path="repos/proj_1_mcp-demo")
        db.add(proj)
        db.flush()
        # 初始化目录与需求文档
        from app.services.worktree_guard import worktree_guard
        worktree_guard.init_project_repo(proj.id, proj.slug)
        proj.repo_rel_path = f"repos/proj_{proj.id}_{proj.slug}"

        policy_md = "所有接口必须进行参数校验与脱敏日志记录。"
        pol = Policy(
            layer="global",
            title="安全红线",
            match_tags=[],
            content_md=policy_md,
            content_sha256=hashlib.sha256(policy_md.encode("utf-8")).hexdigest(),
            is_enabled=True,
            priority=10,
        )
        task = Task(
            project_id=proj.id,
            task_key="dev-1",
            phase="implementation",
            role="developer",
            title="实现订单 API",
            files_scope=["src/orders/"],
            ac_refs=["FR-01/AC-01-1"],
        )
        db.add_all([pol, task])
        db.flush()
        run_req = AgentRun(project_id=proj.id, task_id=task.id, agent_role="requirement", sandbox_mode="workspace-write")
        run_dev = AgentRun(project_id=proj.id, task_id=task.id, agent_role="developer", sandbox_mode="workspace-write")
        run_qa = AgentRun(project_id=proj.id, task_id=task.id, agent_role="qa_reviewer", sandbox_mode="read-only")
        vrun = VerificationRun(
            project_id=proj.id,
            task_id=task.id,
            component_key="backend",
            stage_scope="verification",
            status="failed",
            commands_executed=[{"cmd": "pytest", "exit_code": 1}],
        )
        db.add_all([run_req, run_dev, run_qa, vrun])
        db.commit()
        pid, tid = proj.id, task.id
        rid_req, rid_dev, rid_qa = run_req.id, run_dev.id, run_qa.id
        pol_sha = pol.content_sha256

    ing = ingest_requirement_text(proj, "# 第一章 订单\n\nFR-01 支持订单导出与对账。\n\n# 第二章 权限\n\nFR-02 角色隔离。")

    req_tools = PlatformMcpTools(McpRunContext(pid, tid, rid_req, "requirement", "workspace-write"))
    dev_tools = PlatformMcpTools(McpRunContext(pid, tid, rid_dev, "developer", "workspace-write"))
    qa_tools = PlatformMcpTools(McpRunContext(pid, tid, rid_qa, "qa_reviewer", "read-only"))

    # 1~3. TOC / 按章读取 / 关键词检索
    toc = req_tools.get_document_toc(ing.doc_id)
    assert len(toc["sections"]) == 2
    sec = req_tools.read_document_section(ing.doc_id, toc["sections"][1]["section_id"])
    assert "FR-02 角色隔离" in sec["content_md"]
    hits = dev_tools.search_project_context("订单导出")
    assert hits["matches"]

    # 4~5. 任务契约 / 规则按需拉取并记 SHA-256 指纹
    contract = dev_tools.get_current_task_contract()
    assert contract["task_key"] == "dev-1"
    pols = dev_tools.query_applicable_policies()
    assert pols["policies"][0]["sha256"] == pol_sha

    with db_manager.session() as db:
        snap = db.get(AgentRun, rid_dev).policy_snapshot
        assert pol_sha in snap.values()

    # 6. report_clarifications：无阻塞不挂起，有阻塞写 ActionInboxItem
    r_ok = req_tools.report_clarifications([], [{"topic": "分页", "decision": "默认20条"}])
    assert r_ok["will_pause_for_human"] is False
    r_block = req_tools.report_clarifications(
        [{"id": "Q1", "question": "退款是否退积分?", "options": ["退", "不退"], "impact": "high"}],
        [],
    )
    assert r_block["will_pause_for_human"] is True
    with db_manager.session() as db:
        assert db.query(ActionInboxItem).filter(ActionInboxItem.id == r_block["inbox_item_id"]).first() is not None

    # 7. register_task_trace
    assert dev_tools.register_task_trace(["FR-01/AC-01-1"], ["使用事务"], ["test_order"], [], "完成订单 API")["accepted"]

    # 8. submit_qa_verdict：严禁 developer 或 workspace-write 调用！
    with pytest.raises(PermissionError):
        dev_tools.submit_qa_verdict(True, [], [])
    qa_bad_sandbox = PlatformMcpTools(McpRunContext(pid, tid, rid_qa, "qa_reviewer", "workspace-write"))
    with pytest.raises(PermissionError):
        qa_bad_sandbox.submit_qa_verdict(True, [], [])
    assert qa_tools.submit_qa_verdict(True, [{"ac_ref": "FR-01/AC-01-1", "status": "pass", "evidence": "ok"}], [])["passed"]

    # 9~10. 环境能力 & 最新失败验证查询
    env = await dev_tools.get_environment_capabilities()
    assert "python" in env["tools"]
    fail = qa_tools.get_latest_verification_failure("backend")
    assert fail["verification_id"] is not None
