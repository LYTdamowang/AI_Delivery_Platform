"""多格式无损需求摄入器与章节 TOC 索引生成器（FR-03 / P-08）。

支持：文本、.md、.txt、.docx（含标题层级与 Word 表格转 GFM）、.pdf（PyMuPDF，拦截空白扫描件）、
.xlsx（按工作表转 GFM 表格）及参考图片附件。
无损提取结果写入项目仓库 docs/01-requirements/raw/<name>.extracted.md 并即时提交基准分支；
TOC 索引外置存放于 DATA_ROOT/runtime/context_index/<project_id>/<doc_id>.toc.json。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.core.storage import storage_manager
from app.models import Artifact, ArtifactVersion, Project
from app.core.database import db_manager

RAW_REL_DIR = "docs/01-requirements/raw"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
SUPPORTED_EXTENSIONS = {".md", ".txt", ".docx", ".pdf", ".xlsx", *IMAGE_EXTENSIONS}
_MIN_PDF_NON_WS_CHARS = 20
_FALLBACK_CHUNK_CHARS = 3000
_MAX_SECTION_CHARS = 4000
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_GIT_IDENTITY = (
    "-c", "user.name=AI Delivery Platform",
    "-c", "user.email=platform@ai-delivery.local",
)


class UnsupportedDocumentError(ValueError):
    """不支持的上传文档格式（HTTP 422）。"""


class ScannedDocumentEmptyError(ValueError):
    """空白或纯图片扫描版 PDF（提取有效字符 < 20，P-08，HTTP 422）。"""


@dataclass
class IngestedDocument:
    """摄入完成后的结构化结果。"""

    doc_id: str
    raw_rel_path: str
    extracted_rel_path: str | None
    toc_path: Path | None
    total_chars: int
    section_count: int
    is_image: bool = False
    artifact_id: int | None = None


def _safe_filename(filename: str) -> str:
    base = Path(filename).name.strip()
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "_", base)
    return cleaned or "requirement.md"


def _doc_id_from_rel(rel_path: str) -> str:
    stem = Path(rel_path).name
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("_").lower()
    digest = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:8]
    return f"{slug[:48]}_{digest}"


def _table_to_gfm(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    max_cols = max(len(r) for r in rows)
    norm = [r + [""] * (max_cols - len(r)) for r in rows]
    clean = [[c.replace("\n", " ").replace("|", "\\|").strip() for c in r] for r in norm]
    lines = [
        "| " + " | ".join(clean[0]) + " |",
        "| " + " | ".join("---" for _ in range(max_cols)) + " |",
    ]
    for row in clean[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _extract_docx(path: Path) -> str:
    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    blocks: list[str] = []
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name or "").lower() if para.style else ""
            if style_name.startswith("heading"):
                m = re.search(r"(\d+)", style_name)
                level = min(4, max(1, int(m.group(1)))) if m else 2
                blocks.append(f"{'#' * level} {text}")
            else:
                blocks.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            md_table = _table_to_gfm(rows)
            if md_table:
                blocks.append(md_table)
    return "\n\n".join(blocks).strip() + "\n"


def _extract_pdf(path: Path) -> str:
    try:
        import pymupdf as fitz  # PyMuPDF 2.x
    except ImportError:
        import fitz

    pages: list[str] = []
    total_non_ws = 0
    with fitz.open(str(path)) as pdf:
        for idx, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            total_non_ws += len(re.sub(r"\s+", "", text))
            if text:
                pages.append(f"## Page {idx}\n\n{text}")
    if total_non_ws < _MIN_PDF_NON_WS_CHARS:
        raise ScannedDocumentEmptyError(
            "检测到扫描件或空白 PDF（提取有效字符少于 20 个），请补充文字说明或上传可复制文本版本"
        )
    return "\n\n".join(pages).strip() + "\n"


def _extract_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True, read_only=True)
    parts: list[str] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows: list[list[str]] = []
            for raw_row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in raw_row]
                if any(c.strip() for c in cells):
                    rows.append(cells)
            if rows:
                parts.append(f"## Sheet: {sheet_name}\n\n{_table_to_gfm(rows)}")
    finally:
        wb.close()
    return "\n\n".join(parts).strip() + "\n"


def _split_long_range(lines: list[str], start_line: int, end_line: int, base_title: str, level: int) -> list[dict]:
    """将无子标题的超长段落按约 3,000 字符切为可无损读取的逻辑分块。"""
    chunks: list[dict] = []
    cur_start = start_line
    cur_chars = 0
    part_no = 1
    for ln_idx in range(start_line, end_line + 1):
        line_len = len(lines[ln_idx - 1]) + 1
        if cur_chars > 0 and cur_chars + line_len > _FALLBACK_CHUNK_CHARS:
            chunks.append(
                {
                    "level": level,
                    "title": f"{base_title} (Part {part_no})",
                    "start_line": cur_start,
                    "end_line": ln_idx - 1,
                    "char_count": cur_chars,
                }
            )
            cur_start = ln_idx
            cur_chars = 0
            part_no += 1
        cur_chars += line_len
    if cur_start <= end_line:
        chunks.append(
            {
                "level": level,
                "title": f"{base_title} (Part {part_no})" if part_no > 1 else base_title,
                "start_line": cur_start,
                "end_line": end_line,
                "char_count": cur_chars,
            }
        )
    return chunks


def build_toc_index(doc_id: str, title: str, source_rel_path: str, markdown_text: str) -> dict:
    """解析 Markdown 标题并生成精确行号 TOC 索引（无标题超长章节自动分块）。"""
    lines = markdown_text.splitlines()
    total_lines = max(1, len(lines))
    headings: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines, start=1):
        m = _HEADING_RE.match(line)
        if m:
            headings.append((idx, len(m.group(1)), m.group(2).strip()))

    raw_sections: list[dict] = []
    if not headings:
        raw_sections.extend(_split_long_range(lines, 1, total_lines, title, 1))
    else:
        if headings[0][0] > 1:
            pre_text = "\n".join(lines[: headings[0][0] - 1]).strip()
            if pre_text:
                raw_sections.extend(_split_long_range(lines, 1, headings[0][0] - 1, "前言/概述", 1))
        for i, (ln, lvl, h_title) in enumerate(headings):
            end_ln = headings[i + 1][0] - 1 if i + 1 < len(headings) else total_lines
            sec_chars = len("\n".join(lines[ln - 1 : end_ln]))
            if sec_chars > _MAX_SECTION_CHARS:
                raw_sections.extend(_split_long_range(lines, ln, end_ln, h_title, lvl))
            else:
                raw_sections.append(
                    {
                        "level": lvl,
                        "title": h_title,
                        "start_line": ln,
                        "end_line": end_ln,
                        "char_count": sec_chars,
                    }
                )

    sections = [
        {"section_id": f"sec-{idx:03d}", **sec}
        for idx, sec in enumerate(raw_sections, start=1)
    ]
    return {
        "doc_id": doc_id,
        "title": title,
        "source_rel_path": source_rel_path,
        "total_lines": len(lines),
        "total_chars": len(markdown_text),
        "sections": sections,
    }


def _context_index_dir(project_id: int) -> Path:
    return (storage_manager.data_root / "runtime" / "context_index" / str(project_id)).resolve()


def save_toc_index(project_id: int, toc: dict) -> Path:
    out_dir = _context_index_dir(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{toc['doc_id']}.toc.json"
    path.write_text(json.dumps(toc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def list_project_tocs(project_id: int) -> list[dict]:
    out_dir = _context_index_dir(project_id)
    if not out_dir.is_dir():
        return []
    items: list[dict] = []
    for p in sorted(out_dir.glob("*.toc.json")):
        try:
            items.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return items


def load_toc_index(project_id: int, doc_id: str) -> dict | None:
    path = _context_index_dir(project_id) / f"{doc_id}.toc.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _commit_raw_requirements(repo_path: Path, rel_paths: list[str], message: str) -> None:
    if not (repo_path / ".git").exists():
        return
    status = subprocess.run(
        ["git", "-C", str(repo_path), "status", "--porcelain", "--", *rel_paths],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )
    if status.returncode != 0 or not status.stdout.strip():
        return
    subprocess.run(["git", "-C", str(repo_path), "add", "--", *rel_paths], capture_output=True, timeout=30)
    subprocess.run(
        ["git", "-C", str(repo_path), *_GIT_IDENTITY, "commit", "-q", "-m", message, "--", *rel_paths],
        capture_output=True, timeout=30,
    )


def _upsert_artifact(project_id: int, rel_path: str, title: str, data: bytes) -> int:
    sha = hashlib.sha256(data).hexdigest()
    with db_manager.session() as db:
        art = (
            db.query(Artifact)
            .filter(Artifact.project_id == project_id, Artifact.rel_path == rel_path)
            .first()
        )
        if art is None:
            art = Artifact(project_id=project_id, phase="requirements", artifact_kind="raw_requirement", title=title, rel_path=rel_path, current_version=1, is_client_deliverable=False)
            db.add(art)
            db.flush()
            ver_no = 1
        else:
            ver_no = art.current_version + 1
            art.current_version = ver_no
            art.title = title
        db.add(ArtifactVersion(artifact_id=art.id, version_no=ver_no, content_sha256=sha, size_bytes=len(data), upstream_refs=[]))
        db.commit()
        return art.id


def ingest_requirement_text(project: Project, text: str, filename: str = "requirement.md") -> IngestedDocument:
    """摄入文本需求，生成 TOC 索引并提交入客户项目 main 分支。"""
    return ingest_requirement_bytes(project, filename, text.encode("utf-8"))


def ingest_requirement_bytes(project: Project, filename: str, content: bytes) -> IngestedDocument:
    """无损摄入任意支持格式需求文件（含空白扫描 PDF 拦截与 MD 副产物）。"""
    safe_name = _safe_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedDocumentError(
            f"不支持的文件格式: {ext or '无后缀'}；支持 {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )

    repo_path = (storage_manager.data_root / project.repo_rel_path).resolve()
    raw_rel = f"{RAW_REL_DIR}/{safe_name}"
    raw_target = repo_path / raw_rel
    raw_target.parent.mkdir(parents=True, exist_ok=True)

    # 先写临时字节提取校验，若扫描版 PDF 不合格则不留垃圾文件
    raw_target.write_bytes(content)
    extracted_rel: str | None = None
    markdown_text = ""

    if ext in IMAGE_EXTENSIONS:
        art_id = _upsert_artifact(project.id, raw_rel, f"需求参考图：{safe_name}", content)
        _commit_raw_requirements(repo_path, [raw_rel], f"chore(requirements): add image {safe_name}")
        return IngestedDocument(
            doc_id=_doc_id_from_rel(raw_rel),
            raw_rel_path=raw_rel,
            extracted_rel_path=None,
            toc_path=None,
            total_chars=0,
            section_count=0,
            is_image=True,
            artifact_id=art_id,
        )

    try:
        if ext in (".md", ".txt"):
            markdown_text = content.decode("utf-8", errors="replace")
            extracted_rel = raw_rel
        elif ext == ".docx":
            markdown_text = _extract_docx(raw_target)
            extracted_rel = f"{raw_rel}.extracted.md"
            (repo_path / extracted_rel).write_text(markdown_text, encoding="utf-8")
        elif ext == ".pdf":
            markdown_text = _extract_pdf(raw_target)
            extracted_rel = f"{raw_rel}.extracted.md"
            (repo_path / extracted_rel).write_text(markdown_text, encoding="utf-8")
        elif ext == ".xlsx":
            markdown_text = _extract_xlsx(raw_target)
            extracted_rel = f"{raw_rel}.extracted.md"
            (repo_path / extracted_rel).write_text(markdown_text, encoding="utf-8")
    except ScannedDocumentEmptyError:
        raw_target.unlink(missing_ok=True)
        raise

    doc_id = _doc_id_from_rel(extracted_rel)
    toc = build_toc_index(doc_id, Path(safe_name).stem, extracted_rel, markdown_text)
    toc_path = save_toc_index(project.id, toc)

    commit_paths = [raw_rel]
    if extracted_rel != raw_rel:
        commit_paths.append(extracted_rel)
    _commit_raw_requirements(repo_path, commit_paths, f"chore(requirements): ingest {safe_name}")
    art_id = _upsert_artifact(
        project.id,
        extracted_rel,
        f"需求文档：{Path(safe_name).stem}",
        markdown_text.encode("utf-8"),
    )
    return IngestedDocument(
        doc_id=doc_id,
        raw_rel_path=raw_rel,
        extracted_rel_path=extracted_rel,
        toc_path=toc_path,
        total_chars=len(markdown_text),
        section_count=len(toc["sections"]),
        artifact_id=art_id,
    )
