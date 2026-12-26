"""第三方 API Provider 只读发现、零密钥泄露、JSON-RPC 透传与额度看板降级测试（v2.0.2）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.executors.base import ExecutionRequest, ExecutionStatus
from app.executors.codex_app_server import CodexAppServerExecutor
from app.services.codex_provider_discovery import discover_codex_providers

_ECHO_SERVER = r"""
import json, sys

seen = {}

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    mid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"serverInfo": {"name": "echo"}}})
    elif method in ("thread/start", "thread/resume"):
        seen["method"] = method
        seen["modelProvider"] = params.get("modelProvider")
        seen["model"] = params.get("model")
        send({"jsonrpc": "2.0", "id": mid, "result": {"thread": {"id": params.get("threadId") or "thr-3p"}}})
    elif method == "turn/start":
        send({"jsonrpc": "2.0", "id": mid, "result": {"turn": {"id": "turn-3p"}}})
        send({"jsonrpc": "2.0", "method": "item/completed", "params": {"item": {"type": "agent_message", "text": json.dumps(seen)}}})
        send({"jsonrpc": "2.0", "method": "turn/completed", "params": {"turn": {"status": "completed", "usage": {"inputTokens": 12, "outputTokens": 8}}}})
"""


def test_discover_providers_reads_metadata_without_leaking_secrets(tmp_path: Path, monkeypatch):
    """只读发现 ~/.codex/config.toml：识别第三方 Provider 且绝不泄露 api_key / headers / env。"""
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        """
model = "deepseek-coder"
model_provider = "deepseek"

[model_providers.deepseek]
name = "DeepSeek API"
base_url = "https://api.deepseek.com/v1"
env_key = "DEEPSEEK_TEST_KEY"
wire_api = "chat"
api_key = "sk-must-never-leak-123456"

[model_providers.deepseek.http_headers]
Authorization = "Bearer sk-header-secret-789"

[shell_environment_policy.set]
ANTHROPIC_AUTH_TOKEN = "sk-shell-secret-999"

[profiles.fast]
model = "deepseek-flash"
model_provider = "deepseek"
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("DEEPSEEK_TEST_KEY", "sk-env-val")
    res = discover_codex_providers(cfg)
    raw_json = json.dumps(res, ensure_ascii=False)

    assert res["exists"] is True
    assert res["default_provider"] == "deepseek"
    assert res["default_model"] == "deepseek-coder"
    ds = next(p for p in res["providers"] if p["id"] == "deepseek")
    assert ds["base_url"] == "https://api.deepseek.com/v1"
    assert ds["wire_api"] == "chat"
    assert ds["env_key"] == "DEEPSEEK_TEST_KEY"
    assert ds["env_key_present"] is True
    assert res["profiles"][0]["name"] == "fast"

    # 严格零密钥泄露断言
    assert "sk-must-never-leak" not in raw_json
    assert "sk-header-secret" not in raw_json
    assert "sk-shell-secret" not in raw_json
    assert "sk-env-val" not in raw_json


async def test_app_server_forwards_model_provider_and_model_on_start_and_resume(isolated_env, tmp_path: Path):
    """thread/start 与 thread/resume 均精确透传 modelProvider 与 model。"""
    srv = tmp_path / "echo_server.py"
    srv.write_text(_ECHO_SERVER, encoding="utf-8")
    wt = tmp_path / "wt"
    wt.mkdir()
    ex = CodexAppServerExecutor(server_command=[sys.executable, str(srv)])

    r1 = await ex.execute(
        ExecutionRequest(
            run_id=1,
            project_id=0,
            task_id=None,
            worktree_path=str(wt),
            prompt="hi",
            model_provider="deepseek",
            model="deepseek-v3",
        )
    )
    assert r1.status == ExecutionStatus.COMPLETED
    p1 = json.loads(r1.output)
    assert p1["method"] == "thread/start"
    assert p1["modelProvider"] == "deepseek"
    assert p1["model"] == "deepseek-v3"

    r2 = await ex.execute(
        ExecutionRequest(
            run_id=2,
            project_id=0,
            task_id=None,
            worktree_path=str(wt),
            prompt="continue",
            resume_thread_id="thr-prev",
            model_provider="openrouter",
            model="anthropic/claude-3.7-sonnet",
        )
    )
    assert r2.status == ExecutionStatus.COMPLETED
    p2 = json.loads(r2.output)
    assert p2["method"] == "thread/resume"
    assert p2["modelProvider"] == "openrouter"
    assert p2["model"] == "anthropic/claude-3.7-sonnet"


def test_codex_settings_third_party_quota_degrades_gracefully(api_client):
    """设置第三方 Provider 后，quota 看板跳过官方窗口并明确标注 third_party_api。"""
    upd = api_client.put(
        "/api/v1/settings/codex",
        json={"model_provider": "deepseek", "model": "deepseek-v3"},
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()
    assert body["model_provider"] == "deepseek"
    assert body["model"] == "deepseek-v3"
    assert body["status"]["auth_mode"] == "third_party_api"
    assert body["status"]["effective_provider"] == "deepseek"
    assert "discovery" in body

    bad = api_client.put("/api/v1/settings/codex", json={"model_provider": "bad provider;rm -rf"})
    assert bad.status_code == 422

    quota = api_client.get("/api/v1/settings/codex/quota")
    assert quota.status_code == 200, quota.text
    lr = quota.json()["live_rate_limits"]
    assert lr["available"] is False
    assert lr["mode"] == "third_party_api"
    assert lr["provider"] == "deepseek"
    assert "第三方 API" in lr["message"]
