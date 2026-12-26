"""系统存储隔离配置（DATA_ROOT）与宿主机环境诊断 API（FR-02 / P-06）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.core.database import db_manager
from app.core.storage import StorageLockedError, StorageValidationError, storage_manager
from app.models import Task
from app.schemas.system import EnvironmentReportRead, StorageStatusRead, StorageSwitchRequest
from app.services.environment_doctor import probe_host_environment
from app.services.event_bus import event_bus
from app.services.process_supervisor import process_supervisor

router = APIRouter(prefix="/system")


def _has_running_work() -> bool:
    """检查是否存在运行中的任务或受管子进程（P-06 热切锁）。"""
    if process_supervisor.active_count > 0:
        return True
    with db_manager.session() as db:
        return db.query(Task.id).filter(Task.status == "running").first() is not None


@router.get("/storage", response_model=StorageStatusRead)
def get_storage_status() -> dict:
    """获取当前 DATA_ROOT 状态、磁盘容量与运行锁。"""
    return storage_manager.get_status(locked_by_running_tasks=_has_running_work())


@router.put("/storage", response_model=StorageStatusRead)
def switch_storage_root(payload: StorageSwitchRequest) -> dict:
    """网页端可视化切换 DATA_ROOT（防嵌套 422、运行中禁切 409）。"""
    old_root = str(storage_manager.data_root)

    def _on_before() -> None:
        db_manager.dispose()

    def _on_after(_new_root) -> None:
        db_manager.bind(storage_manager.db_path)
        db_manager.run_migrations()

    try:
        status = storage_manager.switch_data_root(
            payload.data_root,
            migrate_existing=payload.migrate_existing,
            has_running_tasks_fn=_has_running_work,
            on_before_switch_fn=_on_before,
            on_after_switch_fn=_on_after,
        )
    except StorageLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StorageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    event_bus.publish(
        "storage.switched",
        f"DATA_ROOT 已切换至 {status['data_root']}",
        actor="StorageManager",
        why_reason="用户通过系统设置更新运行数据根目录",
        next_action="后续项目仓库、日志与数据库将读写新目录",
        details={
            "previous_data_root": old_root,
            "data_root": status["data_root"],
            "migrate_existing": payload.migrate_existing,
        },
    )
    return status


@router.get("/environment", response_model=EnvironmentReportRead)
async def get_environment_report(refresh: bool = Query(default=False)) -> dict:
    """探测宿主机 OS 与工具链能力并返回优雅降级指引。"""
    return await probe_host_environment(force_refresh=refresh)
