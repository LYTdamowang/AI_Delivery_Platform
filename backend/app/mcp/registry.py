"""内置 10 工具 MCP 注册与权限校验逻辑（docs/04-api-and-mcp-contract.md 第 3.2 节）。

安全红线：
- 不封装普通文件读写 / Shell 命令执行（复用 Codex 原生沙箱工具）。
- 绝不暴露任何推进阶段、审批任务、合并分支的写入接口。
- 严格按 agent_role 与 sandbox_mode 鉴权，submit_qa_verdict 仅限 qa_reviewer + read-only。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, AgentRun, Policy, Project, Task, VerificationRun
from app.services.document_ingestor import list_project_tocs, load_toc_index
from app.services.environment_doctor import probe_host_environment
from app.services.event_bus import event_bus


@dataclass(frozen=True)
class McpRunContext:
    """MCP 调用绑定上下文（绑定单次 AgentRun 身份与只读/写入沙箱）。"""

    project_id: int
    task_id: int | None = None
    run_id: int | None = None
    agent_role: str = "developer"
    sandbox_mode: str = "workspace-write"


def _require_role(ctx: McpRunContext, allowed: set[str], tool_name: str) -> None:
    if ctx.agent_role not in allowed:
        raise PermissionError(
            f"角色 '{ctx.agent_role}' 无权调用工具 '{tool_name}'（仅允许: {sorted(allowed)}）"
        )


def _repo_root(project_id: int) -> Any:
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        return (storage_manager.data_root / proj.repo_rel_path).resolve()


def _record_read_section(run_id: int | None, doc_id: str, section_id: str) -> None:
    if not run_id:
        return
    with db_manager.session() as db:
        run = db.get(AgentRun, run_id)
        if run is None:
            return
        manifest = dict(run.context_manifest or {})
        read_map = dict(manifest.get("read_sections") or {})
        seen = list(read_map.get(doc_id) or [])
        if section_id not in seen:
            seen.append(section_id)
        read_map[doc_id] = seen
        manifest["read_sections"] = read_map
        run.context_manifest = manifest
        db.commit()


def _record_policy_snapshot(run_id: int | None, entries: list[dict[str, Any]]) -> None:
    if not run_id or not entries:
        return
    with db_manager.session() as db:
        run = db.get(AgentRun, run_id)
        if run is None:
            return
        snap = dict(run.policy_snapshot or {})
        for e in entries:
            snap[str(e["id"])] = e["sha256"]
        run.policy_snapshot = snap
        db.commit()


class PlatformMcpTools:
    """实现 10 个正交 MCP 工具的可测试业务逻辑层。"""

    def __init__(self, ctx: McpRunContext) -> None:
        self.ctx = ctx

    # ─── 1~3. 超长文档无损检索 ──────────────────────────────────────────────────

    def get_document_toc(self, doc_id: str) -> dict[str, Any]:
        """获取平台预解析的完整章节目录树（永不截断）。"""
        toc = load_toc_index(self.ctx.project_id, doc_id)
        if toc is None:
            raise FileNotFoundError(f"未找到文档 TOC 索引: {doc_id}")
        return toc

    def read_document_section(
        self,
        doc_id: str,
        section_id: str,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> dict[str, Any]:
        """按章节 ID 或行号范围无损拉取正文，并记录已读章节用于 100% 覆盖核对。"""
        toc = self.get_document_toc(doc_id)
        section = next((s for s in toc["sections"] if s["section_id"] == section_id), None)
        if section is None:
            raise KeyError(f"文档 {doc_id} 不存在章节: {section_id}")

        repo = _repo_root(self.ctx.project_id)
        src_file = (repo / toc["source_rel_path"]).resolve()
        if not src_file.is_relative_to(repo) or not src_file.is_file():
            raise FileNotFoundError(f"源文件不存在或越界: {toc['source_rel_path']}")

        lines = src_file.read_text(encoding="utf-8", errors="replace").splitlines()
        s_ln = max(1, start_line if start_line is not None else int(section["start_line"]))
        e_ln = min(len(lines), end_line if end_line is not None else int(section["end_line"]))
        content_md = "\n".join(lines[s_ln - 1 : e_ln])

        _record_read_section(self.ctx.run_id, doc_id, section_id)
        return {
            "doc_id": doc_id,
            "section_id": section_id,
            "title": section["title"],
            "content_md": content_md,
            "line_range": [s_ln, e_ln],
            "has_more": e_ln < int(section["end_line"]),
        }

    def search_project_context(self, query: str, scope: str = "all", limit: int = 10) -> dict[str, Any]:
        """在原始需求、规格书与五层规则库中做精准关键词检索。"""
        q = (query or "").strip().lower()
        if not q:
            return {"matches": []}
        matches: list[dict[str, Any]] = []
        repo = _repo_root(self.ctx.project_id)

        if scope in ("raw_req", "spec", "all"):
            for toc in list_project_tocs(self.ctx.project_id):
                src = (repo / toc["source_rel_path"]).resolve()
                if not src.is_relative_to(repo) or not src.is_file():
                    continue
                for ln_no, line in enumerate(src.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if q in line.lower():
                        matches.append(
                            {
                                "source": toc["source_rel_path"],
                                "doc_id": toc["doc_id"],
                                "line_no": ln_no,
                                "snippet": line.strip()[:240],
                                "score": 1.0,
                            }
                        )
                        if len(matches) >= limit:
                            return {"matches": matches}

        if scope in ("policies", "all"):
            with db_manager.session() as db:
                policies = db.query(Policy).filter(Policy.is_enabled.is_(True)).all()
                for p in policies:
                    for ln_no, line in enumerate((p.content_md or "").splitlines(), 1):
                        if q in line.lower():
                            matches.append(
                                {
                                    "source": f"policy:{p.id}:{p.layer}",
                                    "line_no": ln_no,
                                    "snippet": line.strip()[:240],
                                    "score": 1.0,
                                }
                            )
                            if len(matches) >= limit:
                                return {"matches": matches}
        return {"matches": matches}

    # ─── 4~5. 任务契约与规则按需拉取 ──────────────────────────────────────────

    def get_current_task_contract(self) -> dict[str, Any]:
        """获取当前子任务的边界契约（文件范围、AC 条款、打回意见）。"""
        if not self.ctx.task_id:
            return {"task_id": None, "note": "当前会话未绑定特定 Task"}
        with db_manager.session() as db:
            task = db.get(Task, self.ctx.task_id)
            if task is None:
                raise LookupError(f"任务不存在: {self.ctx.task_id}")
            return {
                "task_id": task.id,
                "task_key": task.task_key,
                "phase": task.phase,
                "role": task.role,
                "title": task.title,
                "files_scope": list(task.files_scope or []),
                "healed_scope": list(task.healed_scope or []),
                "ac_refs": list(task.ac_refs or []),
                "reject_reason": task.reject_reason or "",
                "parent_revision_of": task.parent_revision_of,
            }

    def query_applicable_policies(self, stack: str | None = None, topic: str | None = None) -> dict[str, Any]:
        """按技术栈/主题拉取启用的五层规则，并记录 SHA-256 指纹至 AgentRun。"""
        with db_manager.session() as db:
            rows = (
                db.query(Policy)
                .filter(Policy.is_enabled.is_(True))
                .order_by(Policy.priority.desc(), Policy.id.asc())
                .all()
            )
            picked: list[dict[str, Any]] = []
            for p in rows:
                tags = [str(t).lower() for t in (p.match_tags or [])]
                if stack and p.layer == "stack" and stack.lower() not in tags:
                    continue
                if topic and topic.lower() not in (p.title + " " + p.content_md).lower():
                    continue
                picked.append(
                    {
                        "id": p.id,
                        "layer": p.layer,
                        "title": p.title,
                        "sha256": p.content_sha256,
                        "content_md": p.content_md,
                    }
                )
        _record_policy_snapshot(self.ctx.run_id, picked)
        return {"policies": picked}

    # ─── 6~8. 结构化语义回传 ───────────────────────────────────────────────────

    def report_clarifications(
        self,
        blocking_questions: list[dict[str, Any]],
        assumptions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """任意研发阶段角色均可调用：结构化上报需求阻塞盲区或跨平台环境硬限制。"""
        _require_role(
            self.ctx,
            {"requirement", "architect", "prototype", "developer", "fixer", "doc_sync"},
            "report_clarifications",
        )
        will_pause = len(blocking_questions) > 0
        if self.ctx.run_id:
            with db_manager.session() as db:
                run = db.get(AgentRun, self.ctx.run_id)
                if run is not None:
                    trace = dict(run.trace_summary or {})
                    trace["clarifications"] = {
                        "blocking_questions": blocking_questions,
                        "assumptions": assumptions,
                    }
                    run.trace_summary = trace
                    db.commit()

        inbox_id: int | None = None
        if will_pause:
            with db_manager.session() as db:
                item = ActionInboxItem(
                    project_id=self.ctx.project_id,
                    task_id=self.ctx.task_id,
                    agent_run_id=self.ctx.run_id,
                    item_type="clarification",
                    status="open",
                    title=f"需求存在 {len(blocking_questions)} 项阻塞盲区待拍板",
                    payload={
                        "blocking_questions": blocking_questions,
                        "assumptions": assumptions,
                    },
                )
                db.add(item)
                db.commit()
                db.refresh(item)
                inbox_id = item.id
            event_bus.publish(
                "inbox.clarification_required",
                f"需求存在 {len(blocking_questions)} 项阻塞盲区，已挂起等待人工拍板",
                project_id=self.ctx.project_id,
                task_id=self.ctx.task_id,
                agent_run_id=self.ctx.run_id,
                severity="warning",
                actor="requirement_agent",
                why_reason="检测到无法合理默认假设的关键业务歧义",
                next_action="在全局 Action Inbox 选择答案后自动继续",
                details={"inbox_item_id": inbox_id},
            )
        return {"accepted": True, "will_pause_for_human": will_pause, "inbox_item_id": inbox_id}

    def register_task_trace(
        self,
        implemented_acs: list[str],
        decisions: list[str],
        test_refs: list[str],
        impacted_docs: list[str],
        summary: str,
    ) -> dict[str, Any]:
        """developer/fixer/prototype/doc_sync 专用：提交任务开发志语义摘要。"""
        _require_role(self.ctx, {"developer", "fixer", "prototype", "doc_sync"}, "register_task_trace")
        if self.ctx.run_id:
            with db_manager.session() as db:
                run = db.get(AgentRun, self.ctx.run_id)
                if run is not None:
                    trace = dict(run.trace_summary or {})
                    trace["task_trace"] = {
                        "implemented_acs": implemented_acs,
                        "decisions": decisions,
                        "test_refs": test_refs,
                        "impacted_docs": impacted_docs,
                        "summary": summary,
                    }
                    run.trace_summary = trace
                    db.commit()
        return {"accepted": True}

    def submit_qa_verdict(
        self,
        passed: bool,
        ac_audits: list[dict[str, Any]],
        defects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """仅限独立只读 qa_reviewer 会话调用，杜绝编码 Agent 自审自过。"""
        _require_role(self.ctx, {"qa_reviewer"}, "submit_qa_verdict")
        if self.ctx.sandbox_mode != "read-only":
            raise PermissionError("submit_qa_verdict 强制要求 sandbox_mode='read-only' 独立会话")
        verdict = {"passed": bool(passed), "ac_audits": ac_audits, "defects": defects}
        if self.ctx.run_id:
            with db_manager.session() as db:
                run = db.get(AgentRun, self.ctx.run_id)
                if run is not None:
                    trace = dict(run.trace_summary or {})
                    trace["qa_verdict"] = verdict
                    run.trace_summary = trace
                    db.commit()
        return {"recorded": True, "passed": bool(passed)}

    # ─── 9~10. 观测只读查询 ────────────────────────────────────────────────────

    async def get_environment_capabilities(self) -> dict[str, Any]:
        """architect/developer/fixer 专用：读取宿主机真实工具链能力快照。"""
        _require_role(self.ctx, {"architect", "developer", "fixer"}, "get_environment_capabilities")
        report = await probe_host_environment()
        tools_map = {t["tool"]: t for t in report["tools"]}
        missing_notes = [t["guidance"] for t in report["tools"] if not t["available"] and t["guidance"]]
        return {"os": report["os_release"], "tools": tools_map, "missing_notes": missing_notes}

    def get_latest_verification_failure(self, component: str | None = None) -> dict[str, Any]:
        """fixer/qa_reviewer 专用：读取最新独立验证失败详情。"""
        _require_role(self.ctx, {"fixer", "qa_reviewer"}, "get_latest_verification_failure")
        with db_manager.session() as db:
            query = db.query(VerificationRun).filter(
                VerificationRun.project_id == self.ctx.project_id,
                VerificationRun.status == "failed",
            )
            if component:
                query = query.filter(VerificationRun.component_key == component)
            row = query.order_by(VerificationRun.id.desc()).first()
            if row is None:
                return {"verification_id": None, "message": "暂无失败的验证记录"}
            return {
                "verification_id": row.id,
                "component_key": row.component_key,
                "stage_scope": row.stage_scope,
                "commands_executed": row.commands_executed,
                "junit_summary": row.junit_summary,
                "screenshot_checks": row.screenshot_checks,
                "qa_verdict": row.qa_verdict,
            }
