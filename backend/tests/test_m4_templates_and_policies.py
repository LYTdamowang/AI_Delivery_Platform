"""M4 测试：安全模板导入防 Zip Slip/剥离 .env 与 .git（P-20）、项目脚手架应用与沉淀、超长规则智能切片（P-09）。"""

from __future__ import annotations

import io
import zipfile

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Policy, Project


def _make_zip_bytes(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def test_template_zip_blocks_slip_and_strips_secrets(api_client):
    """P-20：../evil.txt Zip Slip 返回 422；合法 Zip 自动剥离 .git/.env/node_modules 但保留 .env.example。"""
    evil_zip = _make_zip_bytes({"../evil.txt": "pwned"})
    r_evil = api_client.post(
        "/api/v1/templates/import/zip",
        data={"name": "EvilTpl"},
        files={"file": ("evil.zip", evil_zip, "application/zip")},
    )
    assert r_evil.status_code == 422
    assert "Zip Slip" in r_evil.json()["detail"]

    clean_zip = _make_zip_bytes(
        {
            "src/app.py": "print('ok')\n",
            ".env.example": "API_KEY=\n",
            ".env": "API_KEY=sk-secret-must-strip\n",
            ".git/config": "[core]\n",
            "node_modules/pkg/index.js": "module.exports = {}\n",
        }
    )
    r_ok = api_client.post(
        "/api/v1/templates/import/zip",
        data={"name": "SafeStarter", "showcase_profile": "web_app", "tags": "python,web"},
        files={"file": ("safe.zip", clean_zip, "application/zip")},
    )
    assert r_ok.status_code == 201, r_ok.text
    body = r_ok.json()
    stripped = body["stripped_entries"]
    assert ".env" in stripped
    assert ".git/config" in stripped
    assert "node_modules/pkg/index.js" in stripped

    tpl_dir = storage_manager.data_root / body["storage_rel_path"]
    assert (tpl_dir / "src" / "app.py").is_file()
    assert (tpl_dir / ".env.example").is_file()
    assert not (tpl_dir / ".env").exists()
    assert not (tpl_dir / ".git").exists()

    # 应用模板到新建项目并一键反哺沉淀为新模板
    proj = api_client.post("/api/v1/projects", json={"name": "FromTpl", "template_id": body["id"]})
    assert proj.status_code == 201
    pid = proj.json()["id"]
    with db_manager.session() as db:
        repo = storage_manager.data_root / db.get(Project, pid).repo_rel_path
    assert (repo / "src" / "app.py").is_file()

    promo = api_client.post(f"/api/v1/projects/{pid}/promote-template", json={"name": "PromotedTpl"})
    assert promo.status_code == 201
    assert promo.json()["source_kind"] == "project_promoted"


def test_long_policy_slices_without_tail_truncation_and_updates_sha(api_client):
    """P-09：>10,000 字长规则按标题智能拆分，尾部铁律 100% 留存且编辑后更新 SHA-256。"""
    filler = "代码提交前必须完成类型检查、单元测试与脱敏审查。" * 150
    long_md = (
        f"# 第一章 安全底线\n\n{filler}\n\n"
        f"# 第二章 架构原则\n\n{filler}\n\n"
        f"# 第三章 接口契约\n\n{filler}\n\n"
        "# 终章 尾部门禁铁律\n\nRULE-TAIL-99: 任何对客交付包不得包含运行期日志与密钥。\n"
    )
    assert len(long_md) > 10_000

    resp = api_client.post(
        "/api/v1/policies/import",
        data={"layer": "global", "match_tags": "security"},
        files={"file": ("corp_policy.md", long_md.encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 201, resp.text
    res = resp.json()
    assert res["sliced"] is True
    assert res["slice_count"] >= 4
    assert any("RULE-TAIL-99" in item["content_md"] for item in res["items"])

    first_id = res["items"][0]["id"]
    old_sha = res["items"][0]["content_sha256"]
    upd = api_client.put(f"/api/v1/policies/{first_id}", json={"content_md": "更新后的规则正文"})
    assert upd.status_code == 200
    assert upd.json()["content_sha256"] != old_sha
    with db_manager.session() as db:
        assert db.get(Policy, first_id).content_sha256 == upd.json()["content_sha256"]
