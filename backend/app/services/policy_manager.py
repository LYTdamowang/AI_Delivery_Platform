"""五层 AI 约束规则管理与长文档智能切片器（M4-T2 / P-09）。

五层架构：global / project_type / stack / phase / delivery。
超过 3,000 字的规则文档按 Markdown 标题智能拆分为多张子规则卡片，绝不执行粗暴尾部截断，
每次变更自动重算 `content_sha256` 指纹用于 AgentRun 审计追溯。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.models import Policy
from app.services.document_ingestor import _extract_docx, _extract_pdf

VALID_LAYERS = ("global", "project_type", "stack", "phase", "delivery")
_SLICE_THRESHOLD = 3_000
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")

_DEFAULT_POLICIES = (
    {
        "layer": "global",
        "title": "物理隔离与零硬编码红线",
        "match_tags": [],
        "content_md": "严禁在业务代码或日志中硬编码密钥/绝对盘符路径；所有对外交付包必须通过敏感信息扫描。",
        "priority": 100,
    },
    {
        "layer": "stack",
        "title": "Python 与 FastAPI 工程规范",
        "match_tags": ["python", "fastapi"],
        "content_md": "所有接口使用 Pydantic 校验输入输出；单个业务模块不超过 400 行；核心逻辑需具备真实断言单测。",
        "priority": 80,
    },
    {
        "layer": "phase",
        "title": "需求与架构阶段无损留痕规范",
        "match_tags": ["requirements", "architecture"],
        "content_md": "需求必须具备可验证 AC 条款；架构设计必须包含 Mermaid 总体图与 DAG `tasks.json` 边界。",
        "priority": 70,
    },
    {
        "layer": "delivery",
        "title": "交付门禁与图文码一致要求",
        "match_tags": ["delivery", "verification"],
        "content_md": "所有交付文档严禁留存未决 TODO/TBD 占位符；代码返修后必须同步刷新文档版本与运行截图。",
        "priority": 90,
    },
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _serialize(p: Policy) -> dict[str, Any]:
    return {
        "id": p.id,
        "layer": p.layer,
        "title": p.title,
        "match_tags": list(p.match_tags or []),
        "content_md": p.content_md,
        "content_sha256": p.content_sha256,
        "is_enabled": p.is_enabled,
        "priority": p.priority,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
    }


def seed_default_policies() -> int:
    """幂等初始化五层默认约束规则。"""
    created = 0
    with db_manager.session() as db:
        for spec in _DEFAULT_POLICIES:
            if db.query(Policy).filter(Policy.title == spec["title"]).first() is not None:
                continue
            db.add(
                Policy(
                    layer=spec["layer"],
                    title=spec["title"],
                    match_tags=spec["match_tags"],
                    content_md=spec["content_md"],
                    content_sha256=_sha256(spec["content_md"]),
                    is_enabled=True,
                    priority=spec["priority"],
                )
            )
            created += 1
        if created:
            db.commit()
    return created


def slice_long_policy_markdown(base_title: str, content_md: str) -> list[dict[str, str]]:
    """超过 3,000 字时按 Markdown 标题智能切片，完整保留尾部铁律（P-09）。"""
    text = content_md.strip()
    if len(text) <= _SLICE_THRESHOLD:
        return [{"title": base_title, "content_md": text}]

    lines = text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    cur_title = base_title
    cur_lines: list[str] = []
    for line in lines:
        m = _HEADING_RE.match(line)
        if m:
            if cur_lines and "\n".join(cur_lines).strip():
                sections.append((cur_title, cur_lines))
            cur_title = f"{base_title} · {m.group(2).strip()}"[:200]
            cur_lines = [line]
        else:
            cur_lines.append(line)
    if cur_lines and "\n".join(cur_lines).strip():
        sections.append((cur_title, cur_lines))

    # 若原文档完全无标题，按 2,500 字段落分块保证尾部绝不丢失
    if len(sections) <= 1:
        chunks: list[dict[str, str]] = []
        buf = ""
        part = 1
        for para in text.split("\n\n"):
            if buf and len(buf) + len(para) > 2500:
                chunks.append({"title": f"{base_title} (片段 {part})", "content_md": buf.strip()})
                buf = ""
                part += 1
            buf += (para + "\n\n")
        if buf.strip():
            chunks.append({"title": f"{base_title} (片段 {part})", "content_md": buf.strip()})
        return chunks

    return [{"title": t, "content_md": "\n".join(ls).strip()} for t, ls in sections]


def list_policies(layer: str | None = None) -> list[dict[str, Any]]:
    with db_manager.session() as db:
        q = db.query(Policy)
        if layer and layer in VALID_LAYERS:
            q = q.filter(Policy.layer == layer)
        rows = q.order_by(Policy.priority.desc(), Policy.id.asc()).all()
        return [_serialize(r) for r in rows]


def create_policy(
    *,
    layer: str,
    title: str,
    content_md: str,
    match_tags: list[str] | None = None,
    priority: int = 50,
    is_enabled: bool = True,
) -> dict[str, Any]:
    if layer not in VALID_LAYERS:
        raise ValueError(f"非法规则层级: {layer}")
    clean = content_md.strip()
    with db_manager.session() as db:
        row = Policy(
            layer=layer,
            title=title.strip(),
            match_tags=match_tags or [],
            content_md=clean,
            content_sha256=_sha256(clean),
            priority=priority,
            is_enabled=is_enabled,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize(row)


def update_policy(policy_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    with db_manager.session() as db:
        row = db.get(Policy, policy_id)
        if row is None:
            raise LookupError(f"规则不存在: {policy_id}")
        if "layer" in updates and updates["layer"] is not None:
            if updates["layer"] not in VALID_LAYERS:
                raise ValueError(f"非法规则层级: {updates['layer']}")
            row.layer = updates["layer"]
        if "title" in updates and updates["title"] is not None:
            row.title = str(updates["title"]).strip()
        if "match_tags" in updates and updates["match_tags"] is not None:
            row.match_tags = list(updates["match_tags"])
        if "priority" in updates and updates["priority"] is not None:
            row.priority = int(updates["priority"])
        if "is_enabled" in updates and updates["is_enabled"] is not None:
            row.is_enabled = bool(updates["is_enabled"])
        if "content_md" in updates and updates["content_md"] is not None:
            clean = str(updates["content_md"]).strip()
            row.content_md = clean
            row.content_sha256 = _sha256(clean)
        db.commit()
        db.refresh(row)
        return _serialize(row)


def delete_policy(policy_id: int) -> None:
    with db_manager.session() as db:
        row = db.get(Policy, policy_id)
        if row is None:
            raise LookupError(f"规则不存在: {policy_id}")
        db.delete(row)
        db.commit()


def import_policy_file(
    filename: str,
    content_bytes: bytes,
    *,
    layer: str = "global",
    match_tags: list[str] | None = None,
    priority: int = 60,
) -> dict[str, Any]:
    """导入 .md/.txt/.docx/.pdf 规则文档，超 3,000 字自动智能切片落库（P-09）。"""
    import tempfile

    ext = Path(filename).suffix.lower()
    if ext not in (".md", ".txt", ".docx", ".pdf"):
        raise ValueError(f"不支持的规则格式: {ext}")
    if ext in (".md", ".txt"):
        text = content_bytes.decode("utf-8", errors="replace")
    else:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(content_bytes)
            tmp_path = Path(tmp.name)
        try:
            text = _extract_docx(tmp_path) if ext == ".docx" else _extract_pdf(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    slices = slice_long_policy_markdown(Path(filename).stem, text)
    created_items = [
        create_policy(
            layer=layer,
            title=s["title"],
            content_md=s["content_md"],
            match_tags=match_tags,
            priority=priority,
        )
        for s in slices
    ]
    return {"sliced": len(created_items) > 1, "slice_count": len(created_items), "items": created_items}
