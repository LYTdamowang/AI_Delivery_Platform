"""M5 终验：三大基准技术栈本机真实工具链全链路端到端验收（E2E-A / E2E-B / E2E-C）。"""

from __future__ import annotations

import zipfile

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Artifact, Project
from app.services.export_packager import export_project_bundles, resolve_export_file
from app.services.qa_reviewer import evaluate_qa_verdict
from app.services.showcase_assembler import assemble_showcase_html
from app.services.stage_sealer import cascade_sync_on_revision, seal_phase
from app.services.toolchain_detector import sync_project_components
from app.services.verification_runner import run_project_verification


async def test_e2e_a_python_fullstack_web_app(api_client):
    """E2E-A（web_app）：6 阶段 auto_pilot → 真实 pytest 退出码 0 → 封板 → 返修级联 v2 → 展厅与洁净 Zip。"""
    proj = api_client.post(
        "/api/v1/projects",
        json={
            "name": "E2E-A Web Portal",
            "autonomy_mode": "auto_pilot",
            "showcase_profile": "web_app",
            "requirement_text": "# 门户系统\n\n支持健康检查、业务处理、离线交付展厅。",
        },
    ).json()
    pid = proj["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    run = api_client.post(f"/api/v1/projects/{pid}/pipeline/start?run_until_idle=true", json={"executor_kind": "mock"})
    assert run.status_code == 200
    assert run.json()["current_phase"] == "delivery"

    # 终验通过合并
    inbox = api_client.get(f"/api/v1/inbox?project_id={pid}").json()
    fin = next(i for i in inbox if i["item_type"] == "final_acceptance")
    api_client.post(f"/api/v1/inbox/{fin['id']}/resolve", json={"decision": "approve"})

    # 脱离 AI 实跑 Python 构建与 pytest
    v_res = await run_project_verification(pid)
    assert v_res["status"] == "passed", v_res
    assert evaluate_qa_verdict(pid, v_res["verification_id"])["passed"] is True

    # 封板 + 图表 + 非白屏截图
    seal_arch = await seal_phase(pid, "architecture")
    assert seal_arch["sealed"] is True
    await seal_phase(pid, "prototype")

    # 终验一句话返修 + 文档 v1→v2 与截图反向级联
    rev = api_client.post(
        f"/api/v1/projects/{pid}/revisions",
        json={"feedback": "改为深色主题并补充接口说明", "auto_run": True, "executor_kind": "mock"},
    )
    assert rev.status_code == 201
    c_res = cascade_sync_on_revision(pid, ["src/app_core.py", "docs/03-prototype/index.html"], "深色主题与接口说明")
    assert c_res["updated_docs"]
    with db_manager.session() as db:
        arch = db.query(Artifact).filter(Artifact.project_id == pid, Artifact.rel_path == "docs/02-architecture/architecture.md").first()
        assert arch is not None and arch.current_version >= 2

    # 装配离线展厅与洁净 client.zip
    show = assemble_showcase_html(pid)
    assert show["external_cdn_count"] == 0
    exp = export_project_bundles(pid, "client")
    c_zip = resolve_export_file(exp["bundles"][0]["export_id"])
    with zipfile.ZipFile(c_zip) as zf:
        names = zf.namelist()
        assert "delivery-showcase.html" in names
        assert not any(n.startswith("runs/") or "task-logs/" in n for n in names)


async def test_e2e_b_java_maven_offline_real_build_and_fix(api_client):
    """E2E-B（backend_api）：Windows 真实调用 mvn.cmd -B -o test（P-04）→ 失败硬拦截（P-15）→ 修复转绿 + OpenAPI 展厅。"""
    proj = api_client.post(
        "/api/v1/projects",
        json={"name": "E2E-B Java API", "showcase_profile": "backend_api"},
    ).json()
    pid = proj["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    # 使用本机 D:\Maven\repository 确认已缓存的精确插件与 JUnit Jupiter 版本
    (repo / "pom.xml").write_text(
        """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>com.ai.delivery</groupId>
  <artifactId>e2e-java-api</artifactId>
  <version>1.0.0</version>
  <properties>
    <maven.compiler.source>17</maven.compiler.source>
    <maven.compiler.target>17</maven.compiler.target>
    <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
  </properties>
  <dependencies>
    <dependency>
      <groupId>org.junit.jupiter</groupId>
      <artifactId>junit-jupiter</artifactId>
      <version>5.12.2</version>
      <scope>test</scope>
    </dependency>
    <dependency>
      <groupId>org.junit.platform</groupId>
      <artifactId>junit-platform-launcher</artifactId>
      <version>1.12.2</version>
      <scope>test</scope>
    </dependency>
  </dependencies>
  <build>
    <plugins>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-resources-plugin</artifactId>
        <version>3.3.1</version>
      </plugin>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-compiler-plugin</artifactId>
        <version>3.11.0</version>
      </plugin>
      <plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-surefire-plugin</artifactId>
        <version>3.5.6</version>
      </plugin>
    </plugins>
  </build>
</project>
""",
        encoding="utf-8",
    )
    src_dir = repo / "src" / "main" / "java" / "com" / "demo"
    test_dir = repo / "src" / "test" / "java" / "com" / "demo"
    src_dir.mkdir(parents=True, exist_ok=True)
    test_dir.mkdir(parents=True, exist_ok=True)

    # 先注入故意失败的逻辑，确认真实 mvn -B -o test 被拦截（P-15）
    (src_dir / "Calculator.java").write_text(
        "package com.demo;\npublic class Calculator { public static int sum(int a, int b) { return a - b; } }\n",
        encoding="utf-8",
    )
    (test_dir / "CalculatorTest.java").write_text(
        "package com.demo;\nimport org.junit.jupiter.api.Test;\n"
        "import static org.junit.jupiter.api.Assertions.assertEquals;\n"
        "class CalculatorTest { @Test void testSum() { assertEquals(5, Calculator.sum(2, 3)); } }\n",
        encoding="utf-8",
    )
    v_fail = await run_project_verification(pid, timeout_per_cmd=120.0)
    assert v_fail["status"] == "failed", v_fail
    assert v_fail["junit_summary"]["failures"] >= 1

    # 自动修复源码后复跑真实 mvn -B -o test 至退出码 0
    (src_dir / "Calculator.java").write_text(
        "package com.demo;\npublic class Calculator { public static int sum(int a, int b) { return a + b; } }\n",
        encoding="utf-8",
    )
    v_pass = await run_project_verification(pid, timeout_per_cmd=120.0)
    assert v_pass["status"] == "passed", v_pass
    assert v_pass["junit_summary"]["failures"] == 0
    assert v_pass["junit_summary"]["tests"] >= 1

    show = assemble_showcase_html(pid)
    assert "OpenAPI 离线接口沙箱" in show["html"]


async def test_e2e_c_python_cli_and_go_ios_graceful_degradation(api_client):
    """E2E-C（cli_or_agent + Go/iOS 诊断）：CLI 单测通过 + 终端轨迹展品；Go/iOS 优雅降级无死循环。"""
    p_cli = api_client.post("/api/v1/projects", json={"name": "E2E-C CLI Agent", "showcase_profile": "cli_or_agent"}).json()
    pid = p_cli["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    (repo / "src" / "agent_cli.py").write_text("def greet(u: str) -> str:\n    return f'hi {u.strip()}'\n", encoding="utf-8")
    (repo / "tests" / "test_agent_cli.py").write_text(
        "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n"
        "from agent_cli import greet\n\ndef test_greet():\n    assert greet(' ai ') == 'hi ai'\n",
        encoding="utf-8",
    )
    v = await run_project_verification(pid)
    assert v["status"] == "passed"
    show = assemble_showcase_html(pid)
    assert "终端会话与 Agent 轨迹回放" in show["html"]

    # Go 与 iOS 缺失工具链优雅降级诊断
    p_multi = api_client.post("/api/v1/projects", json={"name": "Go and iOS Check"}).json()
    with db_manager.session() as db:
        m_repo = (storage_manager.data_root / db.get(Project, p_multi["id"]).repo_rel_path).resolve()
    (m_repo / "go.mod").write_text("module example.com/demo\n\ngo 1.22\n", encoding="utf-8")
    (m_repo / "Package.swift").write_text("// swift-tools-version:5.9\n", encoding="utf-8")
    comps = await sync_project_components(p_multi["id"])
    statuses = {c["component_key"]: c["env_status"] for c in comps}
    assert statuses["go-service"] == "degraded_static_only"
    assert statuses["ios-app"] == "degraded_static_only"
