"""M3 测试：防白屏检测（P-16）、Mermaid 离线 SVG 导图、指纹熔断（P-17）与阶段封板/返修级联（P-13）。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, Artifact, ArtifactVersion, Project, Task
from app.services.qa_reviewer import record_failure_and_check_breaker
from app.services.stage_sealer import cascade_sync_on_revision, seal_phase
from app.services.visual_verifier import (
    capture_static_html_screenshot,
    check_screenshot_not_blank,
    export_mermaid_diagrams,
)


def test_blank_screenshot_rejected_and_rendered_html_passes(tmp_path: Path):
    """P-16：纯白 PNG 像素方差过低被拦截；正常 HTML 截图与 Mermaid SVG 导出通过。"""
    blank_png = tmp_path / "blank.png"
    Image.new("RGB", (800, 600), color=(255, 255, 255)).save(blank_png)
    bad = check_screenshot_not_blank(blank_png)
    assert bad["ok"] is False
    assert "空白屏" in bad["reason"]

    sample_html = tmp_path / "index.html"
    sample_html.write_text(
        "<!doctype html><html><head><title>Demo</title></head><body><h1>订单中心</h1><p>核心数据可视化面板</p></body></html>",
        encoding="utf-8",
    )
    ok_png = tmp_path / "ok.png"
    res = capture_static_html_screenshot(sample_html, ok_png)
    assert res["ok"] is True
    assert ok_png.is_file()


def test_circuit_breaker_trips_on_repeated_fingerprint(isolated_env):
    """P-17：连续两次命中同一 error_fingerprint 提前熔断并写入 ActionInboxItem。"""
    with db_manager.session() as db:
        proj = Project(name="Breaker", slug="breaker", repo_rel_path="repos/b")
        db.add(proj)
        db.flush()
        task = Task(project_id=proj.id, task_key="fix-1", phase="implementation", title="Fix", status="running")
        db.add(task)
        db.commit()
        tid = task.id

    r1 = record_failure_and_check_breaker(tid, "fp-same-001", "ZeroDivisionError: division by zero")
    assert r1["tripped"] is False
    r2 = record_failure_and_check_breaker(tid, "fp-same-001", "ZeroDivisionError: division by zero")
    assert r2["tripped"] is True
    assert r2["repeated_fingerprint"] is True
    with db_manager.session() as db:
        assert db.get(Task, tid).status == "failed"
        assert db.query(ActionInboxItem).filter(ActionInboxItem.id == r2["inbox_item_id"], ActionInboxItem.item_type == "circuit_breaker").first() is not None


async def test_stage_seal_git_tag_and_revision_cascade_v2(api_client):
    """阶段自动封板产出 stage/0x-* Git Tag + SVG 图表；返修反向级联递增文档 v1→v2（P-13）。"""
    proj = api_client.post("/api/v1/projects", json={"name": "Seal Demo"}).json()
    pid = proj["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    arch_dir = repo / "docs" / "02-architecture"
    arch_dir.mkdir(parents=True, exist_ok=True)
    (arch_dir / "architecture.md").write_text(
        "# 架构设计\n\n```mermaid\nflowchart LR\n  A[用户] --> B[后端]\n```\n\n详细说明内容超过二十个字符确保通过封板门禁。\n",
        encoding="utf-8",
    )
    diagrams = export_mermaid_diagrams(repo)
    assert len(diagrams) == 1
    assert (repo / diagrams[0]["svg_rel_path"]).is_file()

    sealed = await seal_phase(pid, "architecture")
    assert sealed["sealed"] is True
    assert sealed["git_tag"].startswith("stage/02-architecture-v")

    # 返修修改 src/api.py 与 docs/03-prototype/index.html -> 触发文档递增 & 截图重刷
    proto = repo / "docs" / "03-prototype" / "index.html"
    proto.parent.mkdir(parents=True, exist_ok=True)
    proto.write_text("<html><head><title>UI</title></head><body><h1>深色主题</h1></body></html>", encoding="utf-8")

    # seal_phase 已登记 v1，返修级联第 1 次更新为 v2，第 2 次更新为 v3
    c1 = cascade_sync_on_revision(pid, ["src/api.py", "docs/03-prototype/index.html"], "新增日期筛选与深色主题")
    assert c1["updated_docs"][0]["version_no"] == 2
    c2 = cascade_sync_on_revision(pid, ["src/api.py"], "补充导出参数")
    assert c2["updated_docs"][0]["version_no"] == 3

    with db_manager.session() as db:
        art = db.query(Artifact).filter(Artifact.project_id == pid, Artifact.rel_path == "docs/02-architecture/architecture.md").first()
        assert art is not None and art.current_version == 3
        assert db.query(ArtifactVersion).filter(ArtifactVersion.artifact_id == art.id).count() == 3
