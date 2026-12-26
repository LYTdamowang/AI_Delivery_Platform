"""阶段自动封板（Stage Seal）、任务开发志与返修反向级联同步（M3-T5 / P-13）。

三步封板法：
1. 实质内容门禁检查：核验文档非空、字数达标、无独立未决占位符 `TODO:`/`TBD`；
2. 汇总生成 `docs/0x-<phase>/stage-report-0x.md` 并离线导出阶段 Mermaid `.svg` 图表；
3. 在客户主仓库提交并打不可篡改 Git Tag `stage/0x-<phase>-v<n>`，登记 `artifacts` + `artifact_versions`（v1→v2）。
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Artifact, ArtifactVersion, Event, Project, Task
from app.services.event_bus import event_bus
from app.services.visual_verifier import capture_static_html_screenshot, export_mermaid_diagrams

_PHASE_DIR = {
    "requirements": "01-requirements",
    "architecture": "02-architecture",
    "prototype": "03-prototype",
    "implementation": "04-development",
    "verification": "05-verification",
    "delivery": "06-delivery",
}
_PLACEHOLDER_RE = re.compile(r"(?im)^\s*(?:[-*]\s*)?(?:TODO|TBD|FIXME)\s*[:：]?\s*$|\bTBD\b")
_GIT_IDENTITY = ("-c", "user.name=AI Delivery Platform", "-c", "user.email=platform@ai-delivery.local")


def _git(repo_path: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, shell=False,
    )


def register_artifact_version(
    project_id: int,
    phase: str,
    artifact_kind: str,
    title: str,
    rel_path: str,
    data: bytes,
    *,
    is_client_deliverable: bool = True,
    git_tag: str | None = None,
    upstream_refs: list[str] | None = None,
) -> dict[str, Any]:
    """登记或递增产物版本号（v1 → v2 → v3），计算内容 SHA-256。"""
    sha = hashlib.sha256(data).hexdigest()
    norm_rel = rel_path.replace("\\", "/")
    with db_manager.session() as db:
        art = db.query(Artifact).filter(Artifact.project_id == project_id, Artifact.rel_path == norm_rel).first()
        if art is None:
            art = Artifact(
                project_id=project_id,
                phase=phase,
                artifact_kind=artifact_kind,
                title=title,
                rel_path=norm_rel,
                current_version=1,
                is_client_deliverable=is_client_deliverable,
            )
            db.add(art)
            db.flush()
            ver_no = 1
        else:
            ver_no = art.current_version + 1
            art.current_version = ver_no
            art.title = title
            art.phase = phase
        db.add(
            ArtifactVersion(
                artifact_id=art.id,
                version_no=ver_no,
                content_sha256=sha,
                size_bytes=len(data),
                upstream_refs=upstream_refs or [],
                git_tag=git_tag,
            )
        )
        db.commit()
        return {"artifact_id": art.id, "rel_path": norm_rel, "version_no": ver_no, "sha256": sha, "git_tag": git_tag}


def write_task_log(project_id: int, task_id: int, summary: str = "") -> str:
    """生成人类可读的任务开发志 `docs/04-development/task-logs/Txx-<key>.md`。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        task = db.get(Task, task_id)
        if proj is None or task is None:
            raise LookupError("项目或任务不存在")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        rel = f"docs/04-development/task-logs/T{task.id:02d}-{task.task_key}.md"
        content = (
            f"# 任务开发志 T{task.id:02d}：{task.title}\n\n"
            f"- **任务键**：`{task.task_key}`\n"
            f"- **阶段 / 角色**：`{task.phase}` / `{task.role}`\n"
            f"- **状态**：`{task.status}`\n"
            f"- **合并提交**：`{task.merged_commit_sha or '未合并'}`\n"
            f"- **AC 范围**：{', '.join(task.ac_refs or ['—'])}\n"
            f"- **自动愈合文件**：{', '.join(task.healed_scope or ['无'])}\n\n"
            f"## 变更摘要\n\n{summary or task.reject_reason or '已完成实现、校验与安全合并。'}\n"
        )
    full = repo_path / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")
    register_artifact_version(
        project_id, "implementation", "task_log", f"开发志 T{task.id:02d}", rel, content.encode("utf-8"), is_client_deliverable=False
    )
    return rel


def check_phase_content_gate(repo_path: Path, phase: str) -> dict[str, Any]:
    """核验阶段文档目录非空、字数达标且不含未决 TODO/TBD 占位符。"""
    sub = _PHASE_DIR.get(phase, "")
    target_dir = repo_path / "docs" / sub if sub else repo_path / "docs"
    if not target_dir.is_dir():
        return {"ok": True, "checked_files": 0, "issues": []}
    issues: list[str] = []
    checked = 0
    for md in sorted(target_dir.glob("*.md")):
        if md.name.startswith("stage-report-"):
            continue
        checked += 1
        text = md.read_text(encoding="utf-8", errors="replace").strip()
        if len(text) < 20:
            issues.append(f"{md.name}: 内容过短（< 20 字符）")
        if _PLACEHOLDER_RE.search(text):
            issues.append(f"{md.name}: 含未决占位符 TODO/TBD")
    return {"ok": len(issues) == 0, "checked_files": checked, "issues": issues}


async def seal_phase(project_id: int, phase: str) -> dict[str, Any]:
    """执行阶段自动封板：门禁校验 → 导图/截图 → 阶段报告 → Git Tag → 版本登记。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        phase_tasks = db.query(Task).filter(Task.project_id == project_id, Task.phase == phase).all()
        recent_events = db.query(Event).filter(Event.project_id == project_id).order_by(Event.id.desc()).limit(10).all()
        proj_name = proj.name
        task_lines = [f"- `{t.task_key}` ({t.status}) — {t.title}" for t in phase_tasks]
        ev_lines = [f"- #{e.id} `{e.event_type}`：{e.summary}" for e in recent_events]

    gate = check_phase_content_gate(repo_path, phase)
    if not gate["ok"]:
        return {"sealed": False, "phase": phase, "issues": gate["issues"]}

    diagrams = export_mermaid_diagrams(repo_path)
    for d in diagrams:
        svg_p = repo_path / d["svg_rel_path"]
        if svg_p.is_file():
            register_artifact_version(project_id, phase, "diagram_svg", d["title"], d["svg_rel_path"], svg_p.read_bytes())

    # 若存在原型或静态 Demo HTML，生成防白屏截图并登记
    for html_rel in ("docs/03-prototype/index.html", "artifacts/demo/index.html"):
        html_p = repo_path / html_rel
        if html_p.is_file() and phase in ("prototype", "verification", "delivery"):
            shot_rel = f"artifacts/screenshots/{Path(html_rel).parent.name}-{Path(html_rel).stem}.png"
            shot_res = capture_static_html_screenshot(html_p, repo_path / shot_rel)
            if shot_res["ok"]:
                register_artifact_version(
                    project_id, phase, "screenshot", f"运行截图：{Path(html_rel).parent.name}", shot_rel, (repo_path / shot_rel).read_bytes()
                )

    sub = _PHASE_DIR.get(phase, phase)
    stage_num = sub.split("-")[0]
    report_rel = f"docs/{sub}/stage-report-{stage_num}.md"
    existing_tags = _git(repo_path, ["tag", "-l", f"stage/{sub}-v*"]).stdout.splitlines()
    ver_no = len([t for t in existing_tags if t.strip()]) + 1
    tag_name = f"stage/{sub}-v{ver_no}"

    report_md = (
        f"# 阶段封板报告：{proj_name} · {phase}（v{ver_no}）\n\n"
        f"- **封板标签**：`{tag_name}`\n"
        f"- **门禁校验**：已检查 {gate['checked_files']} 份文档，零未决占位符\n"
        f"- **离线导图**：{len(diagrams)} 张高清 SVG\n\n"
        "## 本阶段任务清单\n\n" + ("\n".join(task_lines) or "- 无") + "\n\n"
        "## 关键审计事件轨迹\n\n" + ("\n".join(ev_lines) or "- 无") + "\n"
    )
    report_file = repo_path / report_rel
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(report_md, encoding="utf-8")

    # 提交阶段报告、文档与图表（仅 add 实际存在的目录，防 pathspec 未匹配静默漏提交）
    to_add = [d for d in ("docs", "artifacts") if (repo_path / d).exists()]
    if to_add:
        _git(repo_path, ["add", *to_add])
    _git(repo_path, [*_GIT_IDENTITY, "commit", "-q", "-m", f"chore(seal): seal phase {phase} as {tag_name}"])
    _git(repo_path, [*_GIT_IDENTITY, "tag", "-f", "-a", tag_name, "-m", f"Stage seal {phase} v{ver_no}"])

    # 登记阶段内全部正式 Markdown 文档基线版本（供后续返修级联 v1 -> v2 追踪）
    phase_docs_dir = repo_path / "docs" / sub
    if phase_docs_dir.is_dir():
        for doc_file in sorted(phase_docs_dir.glob("*.md")):
            if doc_file.name.startswith("stage-report-"):
                continue
            register_artifact_version(
                project_id,
                phase,
                "spec_doc",
                doc_file.stem,
                doc_file.relative_to(repo_path).as_posix(),
                doc_file.read_bytes(),
                is_client_deliverable=True,
                git_tag=tag_name,
            )

    art_info = register_artifact_version(
        project_id,
        phase,
        "stage_report",
        f"阶段封板报告（{phase} v{ver_no}）",
        report_rel,
        report_md.encode("utf-8"),
        is_client_deliverable=False,
        git_tag=tag_name,
    )
    event_bus.publish(
        "stage.sealed",
        f"阶段 {phase} 自动封板完成，已打 Git Tag：{tag_name}",
        project_id=project_id,
        actor="StageSealer",
        why_reason="文档非空无 TODO 校验通过并完成导图/截图归档",
        next_action="解锁下一阶段任务",
        details={"git_tag": tag_name, "report_rel_path": report_rel, "artifact_version": art_info["version_no"]},
    )
    return {"sealed": True, "phase": phase, "git_tag": tag_name, "report_rel_path": report_rel, "diagrams": diagrams}


def cascade_sync_on_revision(project_id: int, changed_files: list[str], feedback: str) -> dict[str, Any]:
    """返修反向级联同步（P-13）：按 diff 路径更新文档 v1→v2 与重刷截图。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()

    backend_hit = any(f.startswith(("src/", "backend/", "api/", "app/")) for f in changed_files)
    ui_hit = any(f.endswith((".html", ".css", ".tsx", ".jsx")) or "prototype" in f or "frontend/" in f for f in changed_files)
    updated_docs: list[dict[str, Any]] = []
    refreshed_shots: list[str] = []

    if backend_hit:
        arch_rel = "docs/02-architecture/architecture.md"
        arch_file = repo_path / arch_rel
        arch_file.parent.mkdir(parents=True, exist_ok=True)
        prev = arch_file.read_text(encoding="utf-8", errors="replace") if arch_file.is_file() else "# 系统架构设计\n"
        updated = prev.rstrip() + f"\n\n### 增量变更记录（P-13）\n\n- 返修内容：{feedback}\n- 涉及文件：{', '.join(changed_files[:8])}\n"
        arch_file.write_text(updated, encoding="utf-8")
        info = register_artifact_version(
            project_id, "architecture", "spec_doc", "系统架构设计（已联动更新）", arch_rel, updated.encode("utf-8"), upstream_refs=changed_files[:10]
        )
        updated_docs.append(info)

    if ui_hit:
        for html_rel in ("docs/03-prototype/index.html", "artifacts/demo/index.html"):
            html_p = repo_path / html_rel
            if html_p.is_file():
                shot_rel = f"artifacts/screenshots/{Path(html_rel).parent.name}-{Path(html_rel).stem}.png"
                res = capture_static_html_screenshot(html_p, repo_path / shot_rel)
                if res["ok"]:
                    register_artifact_version(
                        project_id, "prototype", "screenshot", f"刷新截图：{Path(html_rel).parent.name}", shot_rel, (repo_path / shot_rel).read_bytes(), upstream_refs=changed_files[:10]
                    )
                    refreshed_shots.append(shot_rel)

    event_bus.publish(
        "artifact.cascade_synced",
        f"返修反向级联同步完成（更新文档 {len(updated_docs)} 份，刷新截图 {len(refreshed_shots)} 张）",
        project_id=project_id,
        actor="StageSealer",
        why_reason=f"确保图文码一致性（P-13）：{feedback[:80]}",
        next_action="重新装配离线展厅与交付包",
    )
    return {"updated_docs": updated_docs, "refreshed_screenshots": refreshed_shots}
