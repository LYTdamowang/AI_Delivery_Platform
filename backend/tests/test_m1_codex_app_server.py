"""M1 测试：受管生命周期 codex app-server、智能分级审批（P-10/AC-05-1）、thread/resume（P-14）、QUOTA_HIT 与真机连通检查。"""

from __future__ import annotations

import asyncio
import shutil
import sys
import time
from pathlib import Path

from app.core.database import db_manager
from app.executors.base import ExecutionRequest, ExecutionStatus
from app.executors.codex_app_server import CodexAppServerExecutor
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.codex_settings import check_cli_status, test_connection
from app.services.smart_approval import smart_approval_engine

_MOCK_SERVER_CODE = r"""
import json, sys

mode = sys.argv[1] if len(sys.argv) > 1 else "approval"
seen_resume = None

def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"serverInfo": {"name": "mock-app-server"}}})
    elif method == "thread/resume":
        seen_resume = params.get("threadId")
        send({"jsonrpc": "2.0", "id": mid, "result": {"thread": {"id": seen_resume}}})
    elif method == "thread/start":
        send({"jsonrpc": "2.0", "id": mid, "result": {"thread": {"id": "thr-mock-001"}}})
    elif method == "turn/start":
        tid = params.get("threadId")
        send({"jsonrpc": "2.0", "id": mid, "result": {"turn": {"id": "turn-001"}}})
        if mode == "quota":
            send({"jsonrpc": "2.0", "method": "turn/completed", "params": {"turn": {"status": "failed", "error": "429 usage limit reached"}}})
            break
        if mode == "resume":
            reply = f"resumed={seen_resume}"
            send({"jsonrpc": "2.0", "method": "item/completed", "params": {"item": {"type": "agent_message", "text": reply}}})
            send({"jsonrpc": "2.0", "method": "turn/completed", "params": {"turn": {"status": "completed", "usage": {"inputTokens": 10, "outputTokens": 5}}}})
            break
        # approval mode: 1) safe sandbox command, 2) dangerous out-of-sandbox command
        send({"jsonrpc": "2.0", "id": 9001, "method": "item/commandExecution/requestApproval", "params": {"command": "pytest -q", "cwd": params.get("cwd", "")}})
        r1 = json.loads(sys.stdin.readline())
        send({"jsonrpc": "2.0", "id": 9002, "method": "item/commandExecution/requestApproval", "params": {"command": "rm -rf ../outside"}})
        r2 = json.loads(sys.stdin.readline())
        out = f"safe={r1['result']['decision']},danger={r2['result']['decision']}"
        send({"jsonrpc": "2.0", "method": "item/completed", "params": {"item": {"type": "agent_message", "text": out}}})
        send({"jsonrpc": "2.0", "method": "turn/completed", "params": {"turn": {"status": "completed", "usage": {"inputTokens": 50, "outputTokens": 20}}}})
"""


async def test_smart_approval_auto_accepts_safe_and_suspends_dangerous(isolated_env, tmp_path: Path):
    """P-10 / AC-05-1：沙箱内 pytest 毫秒级自动放行；沙箱外高危命令挂起落库并由决议唤醒同回合继续。"""
    with db_manager.session() as db:
        proj = Project(name="Approval Proj", slug="approval-proj", repo_rel_path="repos/p1")
        db.add(proj)
        db.flush()
        task_row = Task(project_id=proj.id, task_key="t-approval", phase="implementation", role="developer", title="Approval Test", status="running")
        db.add(task_row)
        db.flush()
        run_row = AgentRun(project_id=proj.id, task_id=task_row.id, agent_role="developer", sandbox_mode="workspace-write", status="running")
        db.add(run_row)
        db.commit()
        pid, tid, rid = proj.id, task_row.id, run_row.id

    server_py = tmp_path / "mock_app_server.py"
    server_py.write_text(_MOCK_SERVER_CODE, encoding="utf-8")
    wt_dir = tmp_path / "wt_approval"
    wt_dir.mkdir()

    executor = CodexAppServerExecutor(server_command=[sys.executable, str(server_py), "approval"])
    req = ExecutionRequest(
        run_id=rid,
        project_id=pid,
        task_id=tid,
        worktree_path=str(wt_dir),
        prompt="run checks",
        sandbox_mode="workspace-write",
        timeout_seconds=15.0,
    )

    run_task = asyncio.create_task(executor.execute(req))

    # 等待高危审批进入 ActionInboxItem
    deadline = time.monotonic() + 5.0
    inbox_id = None
    while time.monotonic() < deadline:
        with db_manager.session() as db:
            row = db.query(ActionInboxItem).filter(ActionInboxItem.status == "open").first()
            if row is not None:
                inbox_id = row.id
                break
        await asyncio.sleep(0.05)

    assert inbox_id is not None, "高危命令未触发 ActionInboxItem 审批"
    assert smart_approval_engine.resolve(inbox_id, "decline") is True

    result = await asyncio.wait_for(run_task, timeout=10.0)
    assert result.status == ExecutionStatus.COMPLETED
    assert "safe=accept,danger=decline" in result.output
    assert result.input_tokens == 50
    assert result.output_tokens == 20

    # 回合结束后目录句柄已释放，Windows 可立即删除无 WinError 32（P-03）
    shutil.rmtree(wt_dir)
    assert not wt_dir.exists()


async def test_thread_resume_and_quota_hit(isolated_env, tmp_path: Path):
    """P-14 & P-18：验证 thread/resume 携带历史 thread_id；QUOTA_HIT 正确分类。"""
    server_py = tmp_path / "mock_app_server.py"
    server_py.write_text(_MOCK_SERVER_CODE, encoding="utf-8")
    wt_dir = tmp_path / "wt_misc"
    wt_dir.mkdir()

    ex_resume = CodexAppServerExecutor(server_command=[sys.executable, str(server_py), "resume"])
    r_res = await ex_resume.execute(
        ExecutionRequest(
            run_id=102,
            project_id=0,
            task_id=None,
            worktree_path=str(wt_dir),
            prompt="continue",
            resume_thread_id="thr-prev-999",
        )
    )
    assert r_res.status == ExecutionStatus.COMPLETED
    assert "resumed=thr-prev-999" in r_res.output

    ex_quota = CodexAppServerExecutor(server_command=[sys.executable, str(server_py), "quota"])
    r_q = await ex_quota.execute(
        ExecutionRequest(
            run_id=103,
            project_id=0,
            task_id=None,
            worktree_path=str(wt_dir),
            prompt="trigger quota",
        )
    )
    assert r_q.status == ExecutionStatus.QUOTA_HIT


async def test_real_host_codex_ping_if_authenticated(isolated_env):
    """真机探针：若本机 codex 已登录，验证真实 app-server 握手与实时额度读取。"""
    status = await check_cli_status()
    if not (status["installed"] and status["authenticated"]):
        return
    res = await test_connection(run_ping=True)
    assert res["ok"] is True, f"真机 Ping 失败: {res}"
    assert res["rate_limits"] is not None
