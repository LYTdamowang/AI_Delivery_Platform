"""M5 测试：4 类离线交付展厅、双轨 Zip 内容隔离、sk- 密钥阻断、禁混推平台仓库与本地裸仓真实 git push。"""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, Project
from app.services.export_packager import resolve_export_file


def test_four_showcase_profiles_are_offline_zero_cdn(api_client):
    """4 类 showcase_profile 生成零外部 CDN 的离线自包含 HTML 展厅。"""
    for profile in ("web_app", "mobile_app", "backend_api", "cli_or_agent"):
        p = api_client.post(
            "/api/v1/projects",
            json={"name": f"Show {profile}", "showcase_profile": profile},
        ).json()
        resp = api_client.get(f"/api/v1/projects/{p['id']}/showcase")
        assert resp.status_code == 200
        html = resp.text
        assert profile in html
        assert "https://cdn." not in html
        assert "https://unpkg.com" not in html


def test_dual_zip_isolation_and_secret_leak_blocking(api_client):
    """P-20：client 包剔除 runs/ 与 task-logs/；audit 包保留审计流水；sk- 密钥 100% 阻断。"""
    pid = api_client.post("/api/v1/projects", json={"name": "ExportProj"}).json()["id"]
    with db_manager.session() as db:
        repo = (storage_manager.data_root / db.get(Project, pid).repo_rel_path).resolve()

    (repo / "src" / "app.py").write_text("print('clean')\n", encoding="utf-8")
    (repo / "docs" / "04-development" / "task-logs").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "04-development" / "task-logs" / "T01-core.md").write_text("# log\n", encoding="utf-8")
    (repo / "runs").mkdir(parents=True, exist_ok=True)
    (repo / "runs" / "internal.jsonl").write_text("{}\n", encoding="utf-8")

    exp = api_client.post(f"/api/v1/projects/{pid}/exports", json={"bundle_type": "both"})
    assert exp.status_code == 201, exp.text
    bundles = {b["bundle_type"]: b for b in exp.json()["bundles"]}

    client_zip = resolve_export_file(bundles["client"]["export_id"])
    with zipfile.ZipFile(client_zip) as zf:
        names = zf.namelist()
        assert "delivery-showcase.html" in names
        assert "src/app.py" in names
        assert not any("task-logs/" in n for n in names)
        assert not any(n.startswith("runs/") for n in names)

    audit_zip = resolve_export_file(bundles["audit"]["export_id"])
    with zipfile.ZipFile(audit_zip) as zf:
        names = zf.namelist()
        assert "audit-trail.json" in names
        assert any("task-logs/" in n for n in names)

    # 下载接口正常
    dl = api_client.get(f"/api/v1/exports/{bundles['client']['export_id']}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/zip"

    # 注入伪造 sk- 密钥必须阻断打包（422）
    (repo / "src" / "leak.py").write_text('API_KEY = "sk-' + 'A1b2C3d4E5f6G7h8I9j0K1L2"\n', encoding="utf-8")
    blocked = api_client.post(f"/api/v1/projects/{pid}/exports", json={"bundle_type": "client"})
    assert blocked.status_code == 422
    assert "敏感信息阻断" in blocked.json()["detail"]["message"]


def test_remote_git_blocks_platform_repo_and_requires_force_approval(api_client, tmp_path: Path):
    """P-20：禁绑 AI_Delivery_Platform 仓库；force push 须审批；本地裸仓真实 push 成功。"""
    pid = api_client.post("/api/v1/projects", json={"name": "GitSyncProj"}).json()["id"]

    # 禁绑平台自身仓库
    bad = api_client.put(
        f"/api/v1/projects/{pid}/remote-git",
        json={"remote_url": "https://github.com/LYTdamowang/AI_Delivery_Platform.git"},
    )
    assert bad.status_code == 422

    # 绑定本地裸仓库并真实 push
    bare = tmp_path / "client_remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    ok_bind = api_client.put(f"/api/v1/projects/{pid}/remote-git", json={"remote_url": str(bare)})
    assert ok_bind.status_code == 200

    push_ok = api_client.post(f"/api/v1/projects/{pid}/remote-git/push", json={"branch": "main", "force": False})
    assert push_ok.status_code == 200, push_ok.text
    assert push_ok.json()["pushed"] is True

    # force=True 首次必须挂起进入 Action Inbox
    force_blocked = api_client.post(f"/api/v1/projects/{pid}/remote-git/push", json={"branch": "main", "force": True})
    assert force_blocked.status_code == 409
    inbox_id = force_blocked.json()["detail"]["inbox_item_id"]
    with db_manager.session() as db:
        assert db.get(ActionInboxItem, inbox_id).status == "open"

    # 审批通过后允许 force push
    api_client.post(f"/api/v1/inbox/{inbox_id}/resolve", json={"decision": "approve"})
    force_ok = api_client.post(f"/api/v1/projects/{pid}/remote-git/push", json={"branch": "main", "force": True})
    assert force_ok.status_code == 200

    # 全局效能指标接口
    metrics = api_client.get("/api/v1/metrics/summary")
    assert metrics.status_code == 200
    assert metrics.json()["total_projects"] >= 1
