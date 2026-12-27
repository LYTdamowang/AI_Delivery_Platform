"""流水线 6 阶段标准产物模板生成器（供离线 MockExecutor 演练与契约校验复用）。

确保在无外部 Codex 网络消耗的演练/测试模式下，仍严格走完整
Worktree → Scope → Merge → Stage 封板链路，不跳过任何真实工程路径。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.models import Project, Task

PHASES = (
    "requirements",
    "architecture",
    "prototype",
    "implementation",
    "verification",
    "delivery",
)


def should_skip_prototype(project: Project) -> bool:
    """无 UI 类项目（backend_api / cli_or_agent）允许跳过原型阶段。"""
    return project.showcase_profile in ("backend_api", "cli_or_agent")


def default_phase_tasks(project: Project) -> list[dict[str, Any]]:
    """根据项目展示形态构建初始 6 阶段骨架任务定义（implementation 阶段可由 tasks.json 细化）。"""
    skip_proto = should_skip_prototype(project)
    tasks: list[dict[str, Any]] = [
        {
            "key": "req-spec",
            "title": "需求规格书与 AC 验收标准整理",
            "phase": "requirements",
            "role": "requirement",
            "depends_on": [],
            "files_scope": ["docs/01-requirements/"],
            "ac_refs": ["FR-01/AC-01-1"],
            "requires_review": False,
        },
        {
            "key": "arch-design",
            "title": "系统架构、数据模型与 DAG 任务拆分",
            "phase": "architecture",
            "role": "architect",
            "depends_on": ["req-spec"],
            "files_scope": ["docs/02-architecture/"],
            "ac_refs": ["FR-02/AC-02-1"],
            "requires_review": False,
        },
    ]
    impl_dep = ["arch-design"]
    if not skip_proto:
        tasks.append(
            {
                "key": "proto-ui",
                "title": "高保真交互原型设计与静态展品骨架",
                "phase": "prototype",
                "role": "prototype",
                "depends_on": ["arch-design"],
                "files_scope": ["docs/03-prototype/", "artifacts/demo/"],
                "ac_refs": ["FR-03/AC-03-1"],
                "requires_review": False,
            }
        )
        impl_dep = ["proto-ui"]
    tasks.extend(
        [
            {
                "key": "impl-core",
                "title": "核心业务模块与自动化单元测试实现",
                "phase": "implementation",
                "role": "developer",
                "depends_on": impl_dep,
                "files_scope": ["src/", "tests/"],
                "ac_refs": ["FR-01/AC-01-1", "FR-02/AC-02-1"],
                "requires_review": False,
            },
            {
                "key": "verify-qa",
                "title": "环境适配验证、测试实跑与缺陷修复",
                "phase": "verification",
                "role": "fixer",
                "depends_on": ["impl-core"],
                "files_scope": ["docs/05-verification/", "artifacts/reports/", "src/", "tests/"],
                "ac_refs": ["FR-01/AC-01-1"],
                "requires_review": False,
            },
            {
                "key": "delivery-pack",
                "title": "用户手册、部署指南与终验交付装配",
                "phase": "delivery",
                "role": "doc_sync",
                "depends_on": ["verify-qa"],
                "files_scope": ["docs/06-delivery/", "artifacts/demo/", "README.md"],
                "ac_refs": ["FR-01/AC-01-1"],
                "requires_review": True,
            },
        ]
    )
    return tasks


def materialize_mock_worktree_output(project: Project, task: Task, wt_path: Path) -> list[str]:
    """在离线 MockExecutor 模式下为当前任务生成合规产物文件并写入 Worktree。"""
    written: list[str] = []

    def _put(rel: str, content: str) -> None:
        target = wt_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(rel)

    if task.parent_revision_of:
        rel = f"src/revisions/{task.task_key}.md"
        _put(
            rel,
            f"# 增量返修记录：{task.task_key}\n\n"
            f"- 关联原任务：`{task.parent_revision_of}`\n"
            f"- 返修说明：{task.title}\n"
            f"- 验收目标：{', '.join(task.ac_refs or ['AC-REV-1'])}\n",
        )
        return written

    if task.phase == "requirements":
        _put(
            "docs/01-requirements/requirement-spec.md",
            f"# {project.name} 需求规格说明书\n\n"
            "## 1. 业务目标与范围\n\n"
            f"本项目采用 `{project.showcase_profile}` 交付形态与 `{project.autonomy_mode}` 巡航模式，"
            "完整实现核心业务闭环、自动化校验与离线交付展厅。\n\n"
            "## 2. 功能清单与 AC 验收标准\n\n"
            "- **FR-01**：核心业务处理流程\n"
            "  - `AC-01-1`：系统正常处理输入并返回符合契约的结构化结果，异常场景友好拦截。\n"
            "- **FR-02**：架构与可追溯审计\n"
            "  - `AC-02-1`：所有变更保留版本指纹、开发志与自动化验证证据。\n",
        )
    elif task.phase == "architecture":
        _put(
            "docs/02-architecture/architecture.md",
            f"# {project.name} 系统架构设计\n\n"
            "## 1. 总体架构图\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "  Client[\"客户端/浏览器\"] --> API[\"核心服务层\"]\n"
            "  API --> DB[\"持久化存储\"]\n"
            "  API --> Audit[\"审计与验证引擎\"]\n"
            "```\n\n"
            "## 2. 模块边界\n\n"
            "清晰拆分接口路由、领域服务与数据持久化层，确保单模块可独立测试与替换。\n",
        )
        tasks_json = {
            "version": 1,
            "phase": "implementation",
            "tasks": [
                {
                    "key": "impl-core",
                    "title": "核心业务模块与自动化单元测试实现",
                    "role": "developer",
                    "depends_on": [],
                    "files_scope": ["src/", "tests/"],
                    "ac_refs": ["FR-01/AC-01-1", "FR-02/AC-02-1"],
                    "requires_review": False,
                }
            ],
        }
        _put("docs/02-architecture/tasks.json", json.dumps(tasks_json, ensure_ascii=False, indent=2) + "\n")
    elif task.phase == "prototype":
        _put(
            "docs/03-prototype/index.html",
            "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            f"<title>{project.name} 交互原型</title>"
            "<style>body{font-family:sans-serif;background:#f8fafc;color:#0f172a;padding:32px}"
            ".card{background:#fff;border:1px solid #cbd5e1;border-radius:12px;padding:24px;max-width:720px;margin:auto}"
            "</style></head><body><div class='card'>"
            f"<h1>{project.name}</h1><p>核心功能交互原型已就绪，覆盖全部验收场景。</p>"
            "</div></body></html>\n",
        )
        _put(
            "artifacts/demo/index.html",
            "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            f"<title>{project.name} Demo</title></head>"
            f"<body><main style='padding:24px;font-family:sans-serif'><h2>{project.name} 演示样品</h2>"
            "<p>支持免环境离线打开交互浏览。</p></main></body></html>\n",
        )
    elif task.phase == "implementation":
        _put(
            "src/app_core.py",
            f'"""{project.name} 核心业务模块。"""\n\n'
            "def health_check() -> dict[str, str]:\n"
            f'    return {{"status": "ok", "project": "{project.slug}"}}\n\n'
            "def process_item(name: str) -> dict[str, str]:\n"
            '    cleaned = (name or "").strip()\n'
            '    if not cleaned:\n'
            '        raise ValueError("名称不能为空")\n'
            '    return {"name": cleaned, "state": "processed"}\n',
        )
        _put(
            "tests/test_app_core.py",
            "import sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
            "import pytest\nfrom app_core import health_check, process_item\n\n"
            "def test_health_and_process():\n"
            "    assert health_check()['status'] == 'ok'\n"
            "    assert process_item(' demo ')['name'] == 'demo'\n"
            "    with pytest.raises(ValueError):\n"
            "        process_item('   ')\n",
        )
    elif task.phase == "verification":
        _put(
            "docs/05-verification/test-plan.md",
            f"# {project.name} 验证计划与结论摘要\n\n"
            "- 已覆盖单元测试：核心健康检查、业务输入清洗与空值拦截。\n"
            "- 独立程序验证与只读 QA 审查结论以 `artifacts/reports/verification-evidence.json` 为准。\n",
        )
    elif task.phase == "delivery":
        _put(
            "docs/06-delivery/user-manual.md",
            f"# {project.name} 部署与用户操作手册\n\n"
            "## 1. 快速启动\n\n"
            "请查看根目录 README 并运行自动化测试确认环境就绪。\n\n"
            "## 2. 交付展示\n\n"
            "直接双击打开 `delivery-showcase.html` 即可免环境离线浏览全部图表、截图与交互展品。\n",
        )
        _put(
            "README.md",
            f"# {project.name}\n\n"
            f"由 AI Delivery Platform V2.0 自动交付（形态：`{project.showcase_profile}`）。\n\n"
            "- 核心源码：`src/`\n- 自动化测试：`tests/`\n- 交付文档：`docs/`\n",
        )

    if task.reject_reason:
        _put(
            f"src/rework_{task.task_key}.txt",
            f"Rework applied for qa_round={task.qa_round}: {task.reject_reason}\n",
        )
    return written
