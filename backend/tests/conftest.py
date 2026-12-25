"""M0 测试隔离夹具：每个测试使用独立 tmp_path DATA_ROOT 与 bootstrap.json。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.main import app
from app.services.event_bus import event_bus
from app.services.process_supervisor import process_supervisor


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """隔离 DATA_ROOT 与 bootstrap.json，绝不污染宿主机真实 D:\\AI_Delivery_Data。"""
    data_root = tmp_path / "data_root"
    bootstrap_file = tmp_path / "bootstrap.json"

    monkeypatch.setenv("AI_DELIVERY_DATA_ROOT", str(data_root))
    monkeypatch.setenv("AI_DELIVERY_BOOTSTRAP_FILE", str(bootstrap_file))

    old_bootstrap = storage_manager._bootstrap_override
    old_active = storage_manager._active
    storage_manager._bootstrap_override = bootstrap_file
    storage_manager._active = None
    event_bus.reset()

    db_manager.dispose()
    resolved = storage_manager.initialize()
    db_manager.bind(storage_manager.db_path)
    db_manager.run_migrations()

    try:
        yield {
            "tmp_path": tmp_path,
            "data_root": resolved.path,
            "bootstrap_file": bootstrap_file,
        }
    finally:
        event_bus.shutdown()
        process_supervisor.shutdown_all()
        db_manager.dispose()
        storage_manager._bootstrap_override = old_bootstrap
        storage_manager._active = old_active


@pytest.fixture()
def api_client(isolated_env, monkeypatch: pytest.MonkeyPatch):
    """FastAPI TestClient（通过 bootstrap.json 隔离，绝不触碰宿主机默认 D:\\AI_Delivery_Data）。"""
    import json

    isolated_env["bootstrap_file"].write_text(
        json.dumps({"data_root": str(isolated_env["data_root"])}),
        encoding="utf-8",
    )
    # 允许 PUT /system/storage 切到 bootstrap 来源验证，移除强制 env 覆盖
    monkeypatch.delenv("AI_DELIVERY_DATA_ROOT", raising=False)
    with TestClient(app) as client:
        yield client
