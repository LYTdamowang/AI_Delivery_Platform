"""M3 测试：防伪验证门禁（P-15）、空壳假测拦截、Go/iOS Windows 优雅降级与路径穿越 403。"""

from __future__ import annotations

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Artifact, Project
from app.services.qa_reviewer import evaluate_qa_verdict
from app.services.toolchain_detector import sync_project_components
from app.services.verification_runner import run_project_verification


async def test_fake_test_report_blocked_then_passes_after_fix(api_client):
    """P-15：即使 AI 伪造 test-report.md 宣称全绿，只要真实单测失败即硬拦截；修复后放行且签发 SHA256。"""
    proj = api_client.post("/api/v1/projects", json={"name": "AntiCheat App"}).json()
    pid = proj["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    # 伪造一份全绿报告，但写入真实失败的单测与纯 assert True 假测
    (repo / "test-report.md").write_text("# 测试报告\n\n全部 100% PASSED！\n", encoding="utf-8")
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "from calc import add\n\n"
        "def test_add():\n    assert add(2, 3) == 5\n\n"
        "def test_fake():\n    assert True\n",
        encoding="utf-8",
    )

    v1 = await run_project_verification(pid)
    assert v1["status"] == "failed"
    assert v1["evidence_sha256"]
    qa1 = evaluate_qa_verdict(pid, v1["verification_id"])
    assert qa1["passed"] is False
    assert any("assert True" in d["reason"] for d in qa1["defects"])
    assert any("退出码非 0" in d["reason"] for d in qa1["defects"])

    # 真正修复业务代码并移除空壳假测
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "from calc import add\n\n"
        "def test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    v2 = await run_project_verification(pid)
    assert v2["status"] == "passed"
    qa2 = evaluate_qa_verdict(pid, v2["verification_id"])
    assert qa2["passed"] is True


async def test_go_and_ios_missing_toolchain_degrade_gracefully(api_client):
    """Windows 本机缺失 go / xcodebuild 时标记 degraded_static_only 并附指引，无死循环。"""
    proj = api_client.post("/api/v1/projects", json={"name": "CrossPlatform"}).json()
    pid = proj["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    (repo / ".delivery").mkdir(parents=True, exist_ok=True)
    (repo / ".delivery" / "toolchain.yaml").write_text(
        "version: 1\ncomponents:\n"
        "  - id: go-svc\n    work_dir: .\n    language: go\n    required_tools: [go]\n    test_cmd: go test ./...\n"
        "  - id: ios-app\n    work_dir: .\n    language: swift\n    required_tools: [xcodebuild]\n    build_cmd: xcodebuild -version\n",
        encoding="utf-8",
    )
    comps = await sync_project_components(pid)
    by_key = {c["component_key"]: c for c in comps}
    assert by_key["go-svc"]["env_status"] == "degraded_static_only"
    assert "go" in by_key["go-svc"]["missing_tools"]
    assert by_key["ios-app"]["env_status"] == "degraded_static_only"
    assert "xcodebuild" in by_key["ios-app"]["missing_tools"]

    v = await run_project_verification(pid)
    assert v["status"] == "degraded"


def test_artifact_content_blocks_path_traversal(api_client):
    """产物内容接口严禁 ../ 路径穿越（HTTP 403）。"""
    pid = api_client.post("/api/v1/projects", json={"name": "SafeArt"}).json()["id"]
    with db_manager.session() as db:
        evil = Artifact(
            project_id=pid,
            phase="requirements",
            artifact_kind="spec_doc",
            title="Evil",
            rel_path="../../secret.txt",
            current_version=1,
        )
        db.add(evil)
        db.commit()
        aid = evil.id

    resp = api_client.get(f"/api/v1/artifacts/{aid}/content")
    assert resp.status_code == 403
