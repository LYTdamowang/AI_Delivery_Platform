"""M0 测试：StorageManager 防嵌套/热切锁（P-06）、11 表 Alembic 架构与 WAL 外键约束。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text

from app.core.config import PLATFORM_REPO_ROOT
from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.models import Project, Task
from app.services.process_supervisor import process_supervisor

EXPECTED_TABLES = {
    "projects",
    "project_components",
    "tasks",
    "agent_runs",
    "artifacts",
    "artifact_versions",
    "verification_runs",
    "action_inbox_items",
    "events",
    "templates",
    "policies",
}


def test_alembic_creates_all_11_tables_with_wal_and_fk(isolated_env):
    """验证 Alembic 迁移创建全部 11 张表且开启 WAL 与 foreign_keys。"""
    inspector = inspect(db_manager.engine)
    table_names = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(table_names)

    with db_manager.engine.connect() as conn:
        journal = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        fk = conn.execute(text("PRAGMA foreign_keys")).scalar_one()
    assert str(journal).lower() == "wal"
    assert int(fk) == 1


def test_storage_rejects_nesting_inside_platform_repo_and_parent(api_client):
    """P-06：禁止把 DATA_ROOT 设在平台仓库内或其父目录（HTTP 422）。"""
    nested = str(PLATFORM_REPO_ROOT / "accidental_data")
    resp_nested = api_client.put("/api/v1/system/storage", json={"data_root": nested})
    assert resp_nested.status_code == 422

    resp_self = api_client.put(
        "/api/v1/system/storage", json={"data_root": str(PLATFORM_REPO_ROOT)}
    )
    assert resp_self.status_code == 422

    resp_parent = api_client.put(
        "/api/v1/system/storage", json={"data_root": str(PLATFORM_REPO_ROOT.parent)}
    )
    assert resp_parent.status_code == 422


def test_storage_blocks_hot_switch_when_task_or_process_running(api_client, isolated_env):
    """P-06：存在 running 状态任务时拒绝热切 DATA_ROOT（HTTP 409）。"""
    with db_manager.session() as db:
        proj = Project(
            name="LockTest",
            slug="lock-test",
            repo_rel_path="repos/proj_1_lock-test",
        )
        db.add(proj)
        db.flush()
        task = Task(
            project_id=proj.id,
            task_key="t1",
            phase="implementation",
            title="运行中任务",
            status="running",
        )
        db.add(task)
        db.commit()

    new_root = isolated_env["tmp_path"] / "switched_while_running"
    resp = api_client.put(
        "/api/v1/system/storage",
        json={"data_root": str(new_root), "migrate_existing": False},
    )
    assert resp.status_code == 409


def test_storage_switch_persists_bootstrap_and_emits_event(api_client, isolated_env):
    """正常切换 DATA_ROOT：持久化 bootstrap.json、迁移新库并发射 storage.switched 事件。"""
    new_root = (isolated_env["tmp_path"] / "new_data_root").resolve()
    resp = api_client.put(
        "/api/v1/system/storage",
        json={"data_root": str(new_root), "migrate_existing": True},
    )
    assert resp.status_code == 200, f"unexpected status {resp.status_code}: {resp.text}"
    body = resp.json()
    assert Path(body["data_root"]).resolve() == new_root
    assert body["source"] == "bootstrap"
    assert isolated_env["bootstrap_file"].is_file()
    assert (new_root / "db" / "platform.sqlite3").is_file()

    # 新库中应包含 storage.switched 事件
    events = api_client.get("/api/v1/events").json()
    assert any(e["event_type"] == "storage.switched" for e in events)
    assert process_supervisor.active_count == 0


def test_to_posix_rel_never_leaks_drive_letter(isolated_env):
    """DB 相对路径统一为 POSIX 格式，不硬编码盘符。"""
    target = storage_manager.repos_dir / "proj_1_demo" / "docs" / "spec.md"
    rel = to_posix_rel(target, storage_manager.data_root)
    assert rel == "repos/proj_1_demo/docs/spec.md"
    assert ":" not in rel
    assert "\\" not in rel
