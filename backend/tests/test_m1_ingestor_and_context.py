"""M1 测试：32,000 字长 .docx 无损解析与末尾条款留存、.xlsx 解析、空白扫描 PDF 拦截（P-08）与 ContextEngine 零截断。"""

from __future__ import annotations

import io
from pathlib import Path

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Project
from app.services.context_engine import (
    assemble_context,
    plan_long_prd_batches,
    verify_toc_coverage,
)
from app.services.document_ingestor import load_toc_index


def _build_long_docx_bytes(target_chars: int = 32_000) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("企业交付系统超长需求规格书", level=1)
    filler = "系统需支持高并发任务调度、权限隔离、操作留痕与可追溯审计日志。" * 10
    chapter = 1
    current = 0
    while current < target_chars:
        doc.add_heading(f"第 {chapter} 章 业务模块需求", level=2)
        for _ in range(3):
            doc.add_paragraph(filler)
            current += len(filler)
        chapter += 1

    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).text = "模块"
    table.cell(0, 1).text = "负责人"
    table.cell(0, 2).text = "优先级"
    table.cell(1, 0).text = "审计导出"
    table.cell(1, 1).text = "交付中心"
    table.cell(1, 2).text = "P0"

    doc.add_heading("终章 隐蔽关键验收条款", level=2)
    doc.add_paragraph("FR-99: 支持离线审计导出水印与完整章节覆盖核对。")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_xlsx_bytes() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "功能清单"
    ws.append(["编号", "功能", "验收标准"])
    ws.append(["FR-01", "用户登录", "AC-01-1 错误密码锁定"])
    ws.append(["FR-02", "订单导出", "AC-02-1 支持 Excel"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_blank_pdf_bytes() -> bytes:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    pdf = fitz.open()
    pdf.new_page()
    data = pdf.tobytes()
    pdf.close()
    return data


def test_long_docx_preserves_tail_sentinel_and_triggers_toc_mode(api_client):
    """P-08 / AC-03-1：32,000 字 .docx 提取无损保留末尾 FR-99 与 Word 表格，并触发零截断 TOC 分章模式。"""
    proj_resp = api_client.post("/api/v1/projects", json={"name": "Long PRD Project"})
    assert proj_resp.status_code == 201
    proj_id = proj_resp.json()["id"]

    docx_bytes = _build_long_docx_bytes(32_000)
    upload = api_client.post(
        f"/api/v1/projects/{proj_id}/requirements/upload",
        files={"file": ("enterprise_prd.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert upload.status_code == 200, upload.text
    meta = upload.json()
    assert meta["total_chars"] >= 30_000
    assert meta["section_count"] >= 5

    # 验证 .extracted.md 完整保留表格与终章 FR-99
    with db_manager.session() as db:
        proj = db.get(Project, proj_id)
        assert proj is not None
    extracted_path = storage_manager.data_root / proj.repo_rel_path / meta["extracted_rel_path"]
    extracted_text = extracted_path.read_text(encoding="utf-8")
    assert "FR-99: 支持离线审计导出水印" in extracted_text
    assert "| 审计导出 | 交付中心 | P0 |" in extracted_text

    # 验证 ContextEngine 触发 toc_mcp 模式与 >20k 批次拆分（严禁静默截断）
    ctx = assemble_context(proj, phase="requirements", role="requirement")
    assert ctx.context_manifest["inline_mode"] == "toc_mcp"
    assert ctx.context_manifest["truncated"] is False
    assert "长文档防截断保护" in ctx.prompt
    assert meta["doc_id"] in ctx.context_manifest["long_prd_batches"]
    assert len(plan_long_prd_batches(load_toc_index(proj_id, meta["doc_id"]))) >= 2

    # 未读完前覆盖率 < 1.0；全部读完后 == 1.0
    toc = load_toc_index(proj_id, meta["doc_id"])
    all_ids = [s["section_id"] for s in toc["sections"]]
    assert verify_toc_coverage(proj_id, meta["doc_id"], all_ids[:-1])["complete"] is False
    assert verify_toc_coverage(proj_id, meta["doc_id"], all_ids)["complete"] is True


def test_xlsx_extraction_and_blank_scanned_pdf_rejected(api_client):
    """P-08 / AC-03-2：.xlsx 转为 GFM 表格；空白/纯图片 PDF 拦截返回 422。"""
    proj_id = api_client.post("/api/v1/projects", json={"name": "Formats Test"}).json()["id"]

    xlsx_resp = api_client.post(
        f"/api/v1/projects/{proj_id}/requirements/upload",
        files={"file": ("features.xlsx", _build_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.json()["total_chars"] > 20

    blank_pdf = api_client.post(
        f"/api/v1/projects/{proj_id}/requirements/upload",
        files={"file": ("scan_only.pdf", _build_blank_pdf_bytes(), "application/pdf")},
    )
    assert blank_pdf.status_code == 422
    assert "扫描件或空白 PDF" in blank_pdf.json()["detail"]
