"""V2.1 重构核心能力测试：双模式 API Profile、实时流、对话路由、审批策略与 WinError 32 韧性。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.core.database import db_manager
from app.executors.base import ExecutionRequest, ExecutionStatus
from app.executors.codex_app_server import CodexAppServerExecutor
from app.mcp.registry import McpRunContext, PlatformMcpTools
from app.models import AgentRun, Project, Task
from app.services.codex_api_profiles import get_api_profile_secret
from app.services.event_bus import event_bus
from app.services.merge_engine import merge_task_worktree
from app.services.smart_approval import classify_approval, smart_approval_engine
from app.services.worktree_guard import worktree_guard

_LIVE_SERVER = r"""
import json, sys, time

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
        send({"jsonrpc": "2.0", "id": mid, "result": {"serverInfo": {"name": "live-echo"}}})
    elif method == "thread/start":
        send({"jsonrpc": "2.0", "id": mid, "result": {"thread": {"id": "thr-live"}}})
    elif method == "turn/start":
        send({"jsonrpc": "2.0", "id": mid, "result": {"turn": {"id": "turn-live"}}})
        send({"jsonrpc": "2.0", "method": "item/agentMessage/delta", "params": {"itemId": "m1", "threadId": "thr-live", "turnId": "turn-live", "delta": "正在分析"}})
        send({"jsonrpc": "2.0", "method": "item/reasoning/textDelta", "params": {"itemId": "r1", "threadId": "thr-live", "turnId": "turn-live", "delta": "思考路径"}})
        send({"jsonrpc": "2.0", "id": 9001, "method": "item/tool/requestUserInput", "params": {"questions": [{"id": "q1", "question": "选择主题色？"}]}})
    elif mid == 9001:
        ans = json.dumps(msg.get("result") or {}, ensure_ascii=False)
        send({"jsonrpc": "2.0", "method": "item/completed", "params": {"item": {"type": "agent_message", "id": "m1", "text": f"收到答复:{ans}"}}})
        send({"jsonrpc": "2.0", "method": "turn/completed", "params": {"turn": {"status": "completed", "usage": {"inputTokens": 30, "outputTokens": 20}}}})
    elif method == "turn/steer":
        send({"jsonrpc": "2.0", "id": mid, "result": {"turnId": params.get("expectedTurnId")}})
"""


def test_custom_api_profiles_crud_and_secret_masking(api_client):
    """自定义 API Profile 增删改查、零明文密钥泄露与双模式清晰切换。"""
    secret = "sk-super-secret-value-987654"
    res = api_client.post(
        "/api/v1/settings/codex/profiles",
        json={
            "name": "CompanyGateway",
            "base_url": "https://gateway.example.com/v1",
            "api_key": secret,
            "model": "gpt-4.1",
            "activate": True,
        },
    )
    assert res.status_code == 200, res.text
    raw = res.text
    assert secret not in raw
    prof = res.json()["profile"]
    assert prof["has_api_key"] is True
    assert prof["api_key_masked"].startswith("sk-****")
    assert prof["api_key_masked"].endswith("7654")
    settings = res.json()["settings"]
    assert settings["connection_mode"] == "custom_api"
    assert settings["api_source"] == "platform_profile"
    assert settings["active_profile_id"] == prof["id"]
    assert get_api_profile_secret(prof["id"])["api_key"] == secret

    # 编辑时留空 api_key 保留原密钥
    upd = api_client.post(
        "/api/v1/settings/codex/profiles",
        json={
            "id": prof["id"],
            "name": "CompanyGatewayV2",
            "base_url": "https://gateway.example.com/v2",
            "api_key": "",
            "model": "gpt-4.1-mini",
            "activate": True,
        },
    )
    assert upd.status_code == 200, upd.text
    assert secret not in upd.text
    assert get_api_profile_secret(prof["id"])["api_key"] == secret

    # 切回 ChatGPT OAuth 模式互不干扰
    sw = api_client.put("/api/v1/settings/codex", json={"connection_mode": "chatgpt_oauth"})
    assert sw.status_code == 200
    assert sw.json()["connection_mode"] == "chatgpt_oauth"
    assert sw.json()["status"]["auth_mode"] == "chatgpt_oauth"

    # 删除 Profile
    dl = api_client.delete(f"/api/v1/settings/codex/profiles/{prof['id']}")
    assert dl.status_code == 200
    assert dl.json()["settings"]["active_profile_id"] == ""


async def test_live_delta_user_input_and_ephemeral_bus(isolated_env, tmp_path: Path, api_client):
    """验证流式 Delta、零落库 ephemeral 广播及 requestUserInput 双向唤醒。"""
    p_res = api_client.post("/api/v1/projects", json={"name": "LiveDemo"})
    pid = p_res.json()["id"]

    # ephemeral 广播不落库 SQLite
    ev = event_bus.publish_ephemeral("codex.delta", "chunk", project_id=pid, details={"delta": "hello"})
    assert ev.id < 0
    hist = event_bus.fetch_since(0, project_id=pid)
    assert all(e.event_type != "codex.delta" for e in hist)

    srv = tmp_path / "live_server.py"
    srv.write_text(_LIVE_SERVER, encoding="utf-8")
    wt = tmp_path / "wt_live"
    wt.mkdir()
    ex = CodexAppServerExecutor(server_command=[sys.executable, str(srv)])
    seen_events: list[str] = []

    def _on_ev(kind: str, _msg: str, _details: dict):
        seen_events.append(kind)

    with db_manager.session() as db:
        t_row = Task(project_id=pid, task_key="live-t1", phase="implementation", role="developer", title="LiveTask", status="running")
        db.add(t_row)
        db.flush()
        r_row = AgentRun(project_id=pid, task_id=t_row.id, executor_kind="app_server", agent_role="developer", sandbox_mode="workspace-write", status="running")
        db.add(r_row)
        db.commit()
        real_tid, real_rid = t_row.id, r_row.id

    exec_task = asyncio.create_task(
        ex.execute(
            ExecutionRequest(
                run_id=real_rid,
                project_id=pid,
                task_id=real_tid,
                worktree_path=str(wt),
                prompt="hello",
                on_event=_on_ev,
                timeout_seconds=15.0,
            )
        )
    )

    # 等待 requestUserInput 落库 open clarification，验证 live turn/steer 与答复唤醒
    inbox_id = None
    for _ in range(40):
        await asyncio.sleep(0.05)
        items = api_client.get(f"/api/v1/inbox?status=open&project_id={pid}").json()
        if items:
            inbox_id = items[0]["id"]
            break
    assert inbox_id is not None
    steered = await ex.steer_project(pid, "顺便注意字体对比度")
    assert steered is True
    woke = smart_approval_engine.resolve(inbox_id, "answered", note="深海蓝", questions=[{"id": "q1"}])
    assert woke is True

    result = await exec_task
    assert result.status == ExecutionStatus.COMPLETED
    assert "深海蓝" in result.output
    assert "codex.delta" in seen_events
    assert "agent.message" in seen_events


def test_smart_approval_and_mcp_clarification_roles(isolated_env, api_client):
    """验证工作区内依赖安装自动放行、全局/越界命令拦截，以及开发角色可上报硬环境限制。"""
    wt = str(Path.cwd())
    assert classify_approval("commandExecution/requestApproval", {"command": "pip install -r requirements.txt"}, worktree_path=wt, sandbox_mode="workspace-write")[0] is True
    assert classify_approval("commandExecution/requestApproval", {"command": "npm install"}, worktree_path=wt, sandbox_mode="workspace-write")[0] is True
    assert classify_approval("commandExecution/requestApproval", {"command": "npm install -g foo"}, worktree_path=wt, sandbox_mode="workspace-write")[0] is False
    assert classify_approval("commandExecution/requestApproval", {"command": "pip install --user foo"}, worktree_path=wt, sandbox_mode="workspace-write")[0] is False
    assert classify_approval("commandExecution/requestApproval", {"command": "cat ../secret.env"}, worktree_path=wt, sandbox_mode="workspace-write")[0] is False

    pid = api_client.post("/api/v1/projects", json={"name": "RoleTest"}).json()["id"]
    dev_tools = PlatformMcpTools(McpRunContext(project_id=pid, agent_role="developer", sandbox_mode="workspace-write"))
    out = dev_tools.report_clarifications(
        blocking_questions=[{"id": "os", "question": "Windows 无法编译 xcodebuild，是否降级静态审查？"}],
        assumptions=[],
    )
    assert out["accepted"] is True
    assert out["will_pause_for_human"] is True


def test_overview_enrichment_and_merge_cleanup_resilience(isolated_env, api_client, monkeypatch):
    """验证项目总览丰富字段与合并后 Worktree 清理受阻不回滚/撕裂 Task 完成态。"""
    pid = api_client.post("/api/v1/projects", json={"name": "OverviewProj"}).json()["id"]
    ov = api_client.get("/api/v1/projects/overview").json()
    item = next(p for p in ov["items"] if p["id"] == pid)
    for key in ("computed_status", "completed_task_count", "total_tokens", "artifact_count", "latest_activity_summary"):
        assert key in item

    conv = api_client.get(f"/api/v1/projects/{pid}/conversation")
    assert conv.status_code == 200
    assert conv.json()["is_running"] is False

    # 验证合并后 remove_worktree 抛 PermissionError 不影响 Task.status == completed 与 worktree_rel_path is None
    with db_manager.session() as db:
        proj = db.get(Project, pid)
        assert proj is not None
        repo_path = (Path(proj.repo_rel_path))
        from app.core.storage import storage_manager, to_posix_rel
        abs_repo = (storage_manager.data_root / repo_path).resolve()
        task = Task(project_id=pid, task_key="t-lock", phase="implementation", role="developer", title="LockTest", status="running", files_scope=["src/"])
        db.add(task)
        db.flush()
        wt, branch = worktree_guard.create_worktree(pid, task.id, abs_repo)
        (wt / "src" / "hello.py").write_text("print('ok')\n", encoding="utf-8")
        task.worktree_rel_path = to_posix_rel(wt, storage_manager.data_root)
        task.branch_name = branch
        tid = task.id
        db.commit()

    def _boom(*_a, **_kw):
        raise PermissionError("simulated WinError 32")

    monkeypatch.setattr(worktree_guard, "remove_worktree", _boom)
    res = merge_task_worktree(tid)
    assert res["merged"] is True
    with db_manager.session() as db:
        t_after = db.get(Task, tid)
        assert t_after is not None
        assert t_after.status == "completed"
        assert t_after.worktree_rel_path is None
        assert t_after.merged_commit_sha


def test_zero_diff_merge_never_hijacks_prior_seal_commit(isolated_env, api_client):
    """零改动任务合并不得返回 main 旧提交（如 chore(seal):）导致虚构越界 Diff。"""
    import subprocess
    from app.core.storage import storage_manager, to_posix_rel
    from app.services.merge_engine import extract_commit_split_diff

    pid = api_client.post("/api/v1/projects", json={"name": "ZeroDiffProj"}).json()["id"]
    with db_manager.session() as db:
        proj = db.get(Project, pid)
        abs_repo = (storage_manager.data_root / proj.repo_rel_path).resolve()
        seal_file = abs_repo / "docs" / "04-development" / "stage-report-04.md"
        seal_file.parent.mkdir(parents=True, exist_ok=True)
        seal_file.write_text("# Seal 04\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(abs_repo), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(abs_repo), "-c", "user.name=T", "-c", "user.email=t@t", "commit", "-q", "-m", "chore(seal): seal phase implementation as stage/04-v1"],
            check=True,
        )
        seal_sha = subprocess.run(["git", "-C", str(abs_repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        assert extract_commit_split_diff(abs_repo, seal_sha) == []

        task = Task(project_id=pid, task_key="verify-qa", phase="verification", role="qa_reviewer", title="ZeroDiffQA", status="running", files_scope=["docs/05-verification/"])
        db.add(task)
        db.flush()
        wt, branch = worktree_guard.create_worktree(pid, task.id, abs_repo)
        task.worktree_rel_path = to_posix_rel(wt, storage_manager.data_root)
        task.branch_name = branch
        tid = task.id
        db.commit()

    res = merge_task_worktree(tid)
    assert res["merged"] is True
    assert res["merged_commit_sha"] == ""
    with db_manager.session() as db:
        t_after = db.get(Task, tid)
        assert t_after is not None and t_after.status == "completed"
        assert t_after.merged_commit_sha is None


def test_empty_custom_api_self_heals_to_chatgpt_oauth(api_client, monkeypatch):
    """无自定义 Profile 且无第三方 Provider / OPENAI_API_KEY 时，custom_api 自动回退 chatgpt_oauth。"""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    res = api_client.put(
        "/api/v1/settings/codex",
        json={"connection_mode": "custom_api", "api_source": "platform_profile", "active_profile_id": "", "model_provider": ""},
    )
    assert res.status_code == 200
    st = res.json()["status"]
    assert st["connection_mode"] == "chatgpt_oauth"
    assert st["auth_mode"] == "chatgpt_oauth"


def test_affirmative_chat_approves_awaiting_review_delivery_task(isolated_env, api_client):
    """终验 awaiting_review 状态下发送肯定词（如 '你来决定'）直接合并完成交付。"""
    from app.core.storage import storage_manager, to_posix_rel
    from app.models import ActionInboxItem

    pid = api_client.post("/api/v1/projects", json={"name": "AffirmProj"}).json()["id"]
    with db_manager.session() as db:
        proj = db.get(Project, pid)
        abs_repo = (storage_manager.data_root / proj.repo_rel_path).resolve()
        task = Task(project_id=pid, task_key="delivery-pack", phase="delivery", role="doc_sync", title="Delivery", status="awaiting_review", files_scope=["docs/06-delivery/", "README.md"], requires_review=True)
        db.add(task)
        db.flush()
        wt, branch = worktree_guard.create_worktree(pid, task.id, abs_repo)
        (wt / "README.md").write_text("# Done\n", encoding="utf-8")
        task.worktree_rel_path = to_posix_rel(wt, storage_manager.data_root)
        task.branch_name = branch
        db.add(ActionInboxItem(project_id=pid, task_id=task.id, item_type="final_acceptance", status="open", title="终验确认：delivery-pack", payload={}))
        tid = task.id
        db.commit()

    chat = api_client.post(f"/api/v1/projects/{pid}/chat", json={"message": "你来决定"})
    assert chat.status_code == 200, chat.text
    assert chat.json()["mode"] == "approved_and_merged"
    assert chat.json()["merged"] is True
    with db_manager.session() as db:
        t_after = db.get(Task, tid)
        assert t_after is not None and t_after.status == "completed"
        assert db.query(ActionInboxItem).filter(ActionInboxItem.project_id == pid, ActionInboxItem.status == "open").count() == 0

