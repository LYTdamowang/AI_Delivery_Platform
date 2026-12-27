"""三层无损上下文引擎（ContextEngine，FR-03 / P-08 / P-09）。

严禁任何静默 [:8000] 字符截断：
- 未超预算（<= INLINE_CHAR_BUDGET）：完整全文内联并显式标注字数；
- 超出预算：输出完整章节目录 TOC + 强制按章读取 MCP 工具指令；
- 超过 LONG_PRD_SPLIT_THRESHOLD（20,000 字）：自动规划分章抽取批次并校验 100% 章节覆盖率。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Policy, Project, Task
from app.services.document_ingestor import list_project_tocs, load_toc_index

INLINE_CHAR_BUDGET = 12_000
LONG_PRD_SPLIT_THRESHOLD = 20_000

_PHASE_DELIVERABLE_CONTRACTS: dict[str, str] = {
    "requirements": "请产出 `docs/01-requirements/requirement-spec.md`（含业务目标、功能清单与可验证 AC 验收标准）；若存在无法合理默认假设的重大业务歧义，请调用 `report_clarifications`。",
    "architecture": "请产出 `docs/02-architecture/architecture.md`（含 Mermaid 架构图与模块边界）及可选的 `docs/02-architecture/tasks.json` 实施任务拆分。",
    "prototype": "请产出可免环境离线打开的交互原型 `docs/03-prototype/index.html` 与演示页 `artifacts/demo/index.html`。",
    "implementation": "请在当前 Worktree 完成真实可运行业务代码与自动化单元测试（严禁伪造空壳 `assert True` 测试），并确保本地构建/测试通过。",
    "verification": "请检查/补全环境依赖、实跑全部自动化测试与构建命令，修复任何报错，并产出真实结论摘要 `docs/05-verification/test-plan.md`。",
    "delivery": "请更新根目录 `README.md` 与 `docs/06-delivery/user-manual.md`，确保部署步骤、入口与验收说明与实际代码一致。",
}

_AUTONOMOUS_ENV_RULE = (
    "## 自主环境适配与硬边界上报准则\n"
    "- 请自行检测当前项目所需的依赖与工具链：工作区内缺失的依赖（如 `.venv`、pip 包、`node_modules` 等）请主动安装适配后继续开发；\n"
    "- 若遇到宿主机 OS 物理上无法满足的硬限制（例如在 Windows 上编译 macOS/iOS `xcodebuild` 工程），请勿死循环重试，立即调用 MCP 工具 `report_clarifications` 向人工清晰汇报限制原因与备选方案（如降级静态代码审查/切换构建机），交由人工决策。"
)


@dataclass
class AssembledContext:
    """组装完成的 Prompt 及其可审计清单（供存入 AgentRun）。"""

    prompt: str
    policy_snapshot: dict[str, str]
    context_manifest: dict[str, Any]


def _format_toc_markdown(toc: dict[str, Any]) -> str:
    lines = [
        f"### TOC：{toc['title']}（doc_id=`{toc['doc_id']}`，共 {toc['total_chars']} 字 / {len(toc['sections'])} 章）",
        f"- 源文件：`{toc['source_rel_path']}`",
    ]
    for s in toc["sections"]:
        indent = "  " * max(0, int(s["level"]) - 1)
        lines.append(
            f"{indent}- `{s['section_id']}` {s['title']}（行 {s['start_line']}–{s['end_line']}，{s['char_count']} 字）"
        )
    return "\n".join(lines)


def plan_long_prd_batches(toc: dict[str, Any], *, batch_char_limit: int = 10_000) -> list[list[str]]:
    """为 >20,000 字超长 PRD 生成顺序分章抽取批次（返回 section_id 列表数组）。"""
    batches: list[list[str]] = []
    cur: list[str] = []
    cur_chars = 0
    for sec in toc.get("sections") or []:
        c = int(sec.get("char_count") or 0)
        if cur and cur_chars + c > batch_char_limit:
            batches.append(cur)
            cur = []
            cur_chars = 0
        cur.append(str(sec["section_id"]))
        cur_chars += c
    if cur:
        batches.append(cur)
    return batches


def verify_toc_coverage(project_id: int, doc_id: str, read_sections: list[str]) -> dict[str, Any]:
    """程序化校验 Agent 是否已读取长文档的 100% 章节。"""
    toc = load_toc_index(project_id, doc_id)
    if toc is None:
        return {"doc_id": doc_id, "covered_ratio": 0.0, "missing_sections": [], "complete": False}
    all_ids = [s["section_id"] for s in toc.get("sections") or []]
    seen = set(read_sections)
    missing = [sid for sid in all_ids if sid not in seen]
    ratio = (len(all_ids) - len(missing)) / len(all_ids) if all_ids else 1.0
    return {
        "doc_id": doc_id,
        "total_sections": len(all_ids),
        "read_count": len(all_ids) - len(missing),
        "covered_ratio": round(ratio, 4),
        "missing_sections": missing,
        "complete": len(missing) == 0,
    }


def _select_policies(phase: str, stack_tags: list[str]) -> tuple[list[str], dict[str, str]]:
    """按五层规则切片选取（绝不截断规则尾部，P-09）。"""
    tags_lower = {t.lower() for t in stack_tags if t}
    blocks: list[str] = []
    snapshot: dict[str, str] = {}
    with db_manager.session() as db:
        rows = (
            db.query(Policy)
            .filter(Policy.is_enabled.is_(True))
            .order_by(Policy.priority.desc(), Policy.id.asc())
            .all()
        )
        for p in rows:
            p_tags = {str(t).lower() for t in (p.match_tags or [])}
            include = False
            if p.layer == "global":
                include = True
            elif p.layer == "phase" and (not p_tags or phase.lower() in p_tags):
                include = True
            elif p.layer in ("stack", "project_type") and (not p_tags or bool(p_tags & tags_lower)):
                include = True
            elif p.layer == "delivery" and phase in ("verification", "delivery"):
                include = True
            if include:
                blocks.append(f"### [{p.layer}] {p.title}（SHA256: `{p.content_sha256[:12]}`）\n{p.content_md.strip()}")
                snapshot[str(p.id)] = p.content_sha256
    return blocks, snapshot


def assemble_context(
    project: Project,
    *,
    phase: str,
    role: str,
    task: Task | None = None,
    stack_tags: list[str] | None = None,
    extra_instructions: str = "",
) -> AssembledContext:
    """按阶段精准组装零静默截断 Prompt 与审计清单。"""
    repo_root = (storage_manager.data_root / project.repo_rel_path).resolve()
    parts: list[str] = []
    manifest: dict[str, Any] = {
        "phase": phase,
        "role": role,
        "inline_mode": "full",
        "total_req_chars": 0,
        "truncated": False,
        "toc_doc_ids": [],
        "long_prd_batches": {},
    }

    # 1. 五层规则按需注入（零尾部截断）
    policy_blocks, policy_snapshot = _select_policies(phase, stack_tags or [])
    if policy_blocks:
        parts.append("## 适用项目规范（完整注入，零截断）\n" + "\n\n".join(policy_blocks))

    # 1.5 自主环境适配准则与阶段明确交付物契约
    parts.append(_AUTONOMOUS_ENV_RULE)
    contract_hint = _PHASE_DELIVERABLE_CONTRACTS.get(phase)
    if contract_hint:
        parts.append(f"## 本阶段交付物要求（{phase}）\n{contract_hint}")

    # 2. 任务边界契约
    if task is not None:
        task_lines = [
            "## 当前任务边界契约",
            f"- task_key: `{task.task_key}`",
            f"- 标题: {task.title}",
            f"- 所属阶段: `{task.phase}`",
            f"- 角色: `{task.role}`",
        ]
        if task.files_scope:
            task_lines.append(f"- 声明修改范围: {', '.join(task.files_scope)}")
        if task.ac_refs:
            task_lines.append(f"- 关联验收条款: {', '.join(task.ac_refs)}")
        if task.reject_reason:
            task_lines.append(f"- 上次打回/修复要求（必须逐项落实）:\n  {task.reject_reason}")
        parts.append("\n".join(task_lines))

    # 3. 按阶段路由需求上下文（零静默截断）
    tocs = list_project_tocs(project.id)
    if phase == "requirements" and tocs:
        total_chars = sum(int(t.get("total_chars") or 0) for t in tocs)
        manifest["total_req_chars"] = total_chars
        manifest["toc_doc_ids"] = [t["doc_id"] for t in tocs]

        if total_chars <= INLINE_CHAR_BUDGET:
            manifest["inline_mode"] = "full"
            req_blocks: list[str] = []
            for t in tocs:
                src = (repo_root / t["source_rel_path"]).resolve()
                if src.is_file():
                    body = src.read_text(encoding="utf-8", errors="replace")
                    req_blocks.append(f"### {t['source_rel_path']}（完整全文 · 共 {len(body)} 字）\n{body}")
            parts.append(f"## 原始需求材料（[完整全文 · 共 {total_chars} 字 · 零截断]）\n" + "\n\n".join(req_blocks))
        else:
            manifest["inline_mode"] = "toc_mcp"
            toc_texts = [_format_toc_markdown(t) for t in tocs]
            for t in tocs:
                if int(t.get("total_chars") or 0) > LONG_PRD_SPLIT_THRESHOLD:
                    manifest["long_prd_batches"][t["doc_id"]] = plan_long_prd_batches(t)
            warning = (
                f"## 原始需求材料（[长文档防截断保护 · 共 {total_chars} 字 / "
                f"{sum(len(t['sections']) for t in tocs)} 章 · 严禁仅凭摘要下结论]）\n"
                "注意：全文超过内联预算，平台未做任何静默截断。\n"
                "你**必须**依次调用 MCP 工具 `read_document_section(doc_id, section_id)`（或按行号读取源文件）"
                "逐章读完下方全部章节后，再输出规格与调用 `report_clarifications`。\n\n"
                + "\n\n".join(toc_texts)
            )
            parts.append(warning)
    elif phase != "requirements":
        spec_file = repo_root / "docs" / "01-requirements" / "requirement-spec.md"
        if spec_file.is_file():
            manifest["inline_mode"] = "stage_scoped_spec"
            parts.append(
                f"## 阶段上下文指引\n请依据已确认的规格书 `docs/01-requirements/requirement-spec.md` 与当前任务契约执行；"
                f"如需查阅原始需求细节，请使用 MCP 工具 `search_project_context` 或 `read_document_section`。"
            )

    if extra_instructions.strip():
        parts.append("## 附加指令\n" + extra_instructions.strip())

    return AssembledContext(
        prompt="\n\n".join(parts),
        policy_snapshot=policy_snapshot,
        context_manifest=manifest,
    )
