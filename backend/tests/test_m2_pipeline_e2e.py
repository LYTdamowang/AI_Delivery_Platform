"""M2 端到端测试：单脑 6 阶段 auto_pilot 跑通至终验挂起 + 增量返修派生（P-13）+ 双栏 Diff API。"""

from __future__ import annotations

from app.core.database import db_manager
from app.models import ActionInboxItem, Task


def test_six_phase_autopilot_to_final_acceptance_and_revision(api_client):
    """完整跑通 requirements → architecture → prototype → implementation → verification → delivery 终验。"""
    proj = api_client.post(
        "/api/v1/projects",
        json={
            "name": "Order Hub",
            "autonomy_mode": "auto_pilot",
            "showcase_profile": "web_app",
            "requirement_text": "# 订单管理\n\n支持创建订单、查询与导出。",
        },
    )
    assert proj.status_code == 201
    pid = proj.json()["id"]

    run = api_client.post(
        f"/api/v1/projects/{pid}/pipeline/start?run_until_idle=true",
        json={"executor_kind": "mock"},
    )
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["stop_reason"] == "awaiting_review"
    assert body["current_phase"] == "delivery"
    assert body["executed_count"] == 6

    # 检查 DAG 接口与终验待办
    dag = api_client.get(f"/api/v1/projects/{pid}/tasks").json()
    assert len(dag["nodes"]) == 6
    assert len(dag["edges"]) >= 5
    delivery_node = next(n for n in dag["nodes"] if n["phase"] == "delivery")
    assert delivery_node["status"] == "awaiting_review"

    diff_resp = api_client.get(f"/api/v1/tasks/{delivery_node['id']}/diff")
    assert diff_resp.status_code == 200
    assert diff_resp.json()["files"]

    # 回归验证：auto_pilot 自动合并并清理 Worktree 后的已完成任务（--no-ff 双父 Merge Commit）仍可回看历史双栏 Diff
    impl_node = next(n for n in dag["nodes"] if n["phase"] == "implementation")
    assert impl_node["status"] == "completed"
    merged_diff = api_client.get(f"/api/v1/tasks/{impl_node['id']}/diff")
    assert merged_diff.status_code == 200
    m_body = merged_diff.json()
    assert m_body["worktree_alive"] is False
    assert m_body["files"], "已合并任务历史 Diff 不应为空"
    assert any(r["type"] == "add" and r["new_text"] for f in m_body["files"] for r in f["rows"])

    inbox = api_client.get(f"/api/v1/inbox?project_id={pid}").json()
    assert any(i["item_type"] == "final_acceptance" for i in inbox)

    # 终验通过合并
    fin_item = next(i for i in inbox if i["item_type"] == "final_acceptance")
    res = api_client.post(f"/api/v1/inbox/{fin_item['id']}/resolve", json={"decision": "approve", "note": "验收通过"})
    assert res.status_code == 200
    assert res.json()["review_result"]["merged"] is True

    # P-13：一句话增量返修派生带 parent_revision_of 的新任务，严禁回退已 completed 任务
    rev = api_client.post(
        f"/api/v1/projects/{pid}/revisions",
        json={"feedback": "将首页改为深色主题", "auto_run": True, "executor_kind": "mock"},
    )
    assert rev.status_code == 201, rev.text
    rev_body = rev.json()
    assert rev_body["parent_revision_of"] is not None
    assert rev_body["execution"]["status"] == "completed"

    with db_manager.session() as db:
        orig_tasks = db.query(Task).filter(Task.project_id == pid, Task.parent_revision_of.is_(None)).all()
        assert all(t.status == "completed" for t in orig_tasks)
        assert db.query(ActionInboxItem).filter(ActionInboxItem.project_id == pid, ActionInboxItem.status == "open").count() == 0
