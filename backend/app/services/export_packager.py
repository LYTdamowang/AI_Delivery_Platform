"""双轨 Zip 交付包导出器与敏感密钥阻断扫描器（ExportPackager，M5-T2 / P-20）。

- `client` 对客洁净交付包：包含源码、测试、正式文档、图表/截图、`artifacts/demo/`、
  `delivery-showcase.html`、`README.md`；100% 排除 `runs/`、`task-logs/`、`stage-report-*.md` 与内部草稿。
- `audit` 对内全证据归档包：完整包含交付物 + `task-logs/` + `stage-report-*.md` +
  签名 `verification-evidence.json` + 脱敏 `audit-trail.json`（事件/Run/产物版本血缘）。
- 打包与推送前统一强制执行密钥正则/私钥头/`.env` 阻断扫描（P-20）。
"""

from __future__ import annotations

import json
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import AgentRun, Artifact, ArtifactVersion, Event, Project
from app.services.showcase_assembler import assemble_showcase_html
from app.utils.redact import redact_data

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "target"}
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI/API Key (sk-)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub PAT", re.compile(r"\bghp_[A-Za-z0-9]{30,}\b")),
    ("Private Key Header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
_TEXT_EXTS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".swift", ".md", ".txt",
    ".json", ".yaml", ".yml", ".xml", ".html", ".css", ".toml", ".ini", ".cfg", ".sh", ".env",
}


class SecretLeakBlockedError(ValueError):
    """检测到敏感密钥、私钥头或未剥离 .env 文件，已阻断打包/推送（P-20）。"""

    def __init__(self, findings: list[dict[str, Any]]) -> None:
        self.findings = findings
        first = findings[0]
        super().__init__(f"敏感信息阻断：{first['file']} ({first['rule']})，共 {len(findings)} 处违规")


def scan_repo_secrets(repo_path: Path) -> list[dict[str, Any]]:
    """扫描仓库全部非忽略文件，命中 .env / sk- / AKIA / ghp_ / 私钥头立即报告。"""
    findings: list[dict[str, Any]] = []
    for p in sorted(repo_path.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(repo_path)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        fname = p.name.lower()
        if fname == ".env" or (fname.startswith(".env.") and fname != ".env.example"):
            findings.append({"file": rel.as_posix(), "line": 0, "rule": "Forbidden .env file"})
            continue
        if p.suffix.lower() not in _TEXT_EXTS or p.stat().st_size > 5 * 1024 * 1024:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for rule_name, pat in _SECRET_PATTERNS:
                if pat.search(line):
                    findings.append({"file": rel.as_posix(), "line": line_no, "rule": rule_name})
    return findings


def _is_audit_only(rel_posix: str) -> bool:
    if rel_posix.startswith("runs/") or "/runs/" in rel_posix:
        return True
    if rel_posix.startswith("docs/04-development/task-logs/"):
        return True
    if Path(rel_posix).name.startswith("stage-report-"):
        return True
    if rel_posix.startswith("docs/01-requirements/raw/"):
        return True
    return False


def _build_audit_trail_json(project_id: int) -> bytes:
    with db_manager.session() as db:
        events = db.query(Event).filter(Event.project_id == project_id).order_by(Event.id.asc()).all()
        runs = db.query(AgentRun).filter(AgentRun.project_id == project_id).order_by(AgentRun.id.asc()).all()
        arts = db.query(Artifact).filter(Artifact.project_id == project_id).all()
        versions = (
            db.query(ArtifactVersion)
            .filter(ArtifactVersion.artifact_id.in_([a.id for a in arts]))
            .order_by(ArtifactVersion.id.asc())
            .all()
            if arts
            else []
        )
        payload = {
            "project_id": project_id,
            "exported_at": datetime.now(UTC).isoformat(),
            "events": [
                {
                    "id": e.id,
                    "event_type": e.event_type,
                    "actor": e.actor,
                    "summary": e.summary,
                    "why_reason": e.why_reason,
                    "next_action": e.next_action,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in events
            ],
            "agent_runs": [
                {
                    "id": r.id,
                    "task_id": r.task_id,
                    "agent_role": r.agent_role,
                    "status": r.status,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "policy_snapshot": r.policy_snapshot,
                }
                for r in runs
            ],
            "artifact_versions": [
                {
                    "artifact_id": v.artifact_id,
                    "version_no": v.version_no,
                    "content_sha256": v.content_sha256,
                    "git_tag": v.git_tag,
                }
                for v in versions
            ],
        }
    return json.dumps(redact_data(payload), ensure_ascii=False, indent=2).encode("utf-8")


def _write_bundle(repo_path: Path, project_id: int, bundle_type: str, out_zip: Path) -> dict[str, Any]:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    added: list[str] = []
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(repo_path.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(repo_path)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            rel_posix = rel.as_posix()
            # 严禁将平台 runs/ 日志混入任何对客包
            if bundle_type == "client" and _is_audit_only(rel_posix):
                continue
            zf.write(p, arcname=rel_posix)
            added.append(rel_posix)
        if bundle_type == "audit":
            zf.writestr("audit-trail.json", _build_audit_trail_json(project_id))
            added.append("audit-trail.json")
    return {
        "export_id": f"{project_id}_{out_zip.name}",
        "bundle_type": bundle_type,
        "filename": out_zip.name,
        "file_count": len(added),
        "size_bytes": out_zip.stat().st_size,
        "files": added[:100],
    }


def export_project_bundles(project_id: int, bundle_type: str = "both") -> dict[str, Any]:
    """执行密钥扫描并生成 client / audit / both 双轨交付 Zip。"""
    if bundle_type not in ("client", "audit", "both"):
        raise ValueError(f"不支持的打包类型: {bundle_type}")
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()

    findings = scan_repo_secrets(repo_path)
    if findings:
        raise SecretLeakBlockedError(findings)

    # 先确保离线交付展厅是最新的
    assemble_showcase_html(project_id)

    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    export_dir = (storage_manager.data_root / "runtime" / "exports" / f"proj_{project_id}").resolve()
    bundles: list[dict[str, Any]] = []
    if bundle_type in ("client", "both"):
        bundles.append(_write_bundle(repo_path, project_id, "client", export_dir / f"client-delivery-{ts}.zip"))
    if bundle_type in ("audit", "both"):
        bundles.append(_write_bundle(repo_path, project_id, "audit", export_dir / f"audit-archive-{ts}.zip"))
    return {"project_id": project_id, "bundle_type": bundle_type, "bundles": bundles}


def resolve_export_file(export_id: str) -> Path:
    """根据 export_id 安全定位可下载 Zip 文件（防路径穿越）。"""
    if "/" in export_id or "\\" in export_id or ".." in export_id or "_" not in export_id:
        raise PermissionError("非法 export_id")
    pid_str, filename = export_id.split("_", 1)
    if not pid_str.isdigit() or not filename.endswith(".zip"):
        raise PermissionError("非法 export_id 格式")
    base = (storage_manager.data_root / "runtime" / "exports" / f"proj_{pid_str}").resolve()
    target = (base / filename).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise FileNotFoundError("导出包不存在")
    return target
