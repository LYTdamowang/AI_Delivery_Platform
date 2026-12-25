"""健康检查路由。"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings
from app.core.storage import storage_manager
from app.services.process_supervisor import process_supervisor

router = APIRouter()


@router.get("/health")
def health_check() -> dict:
    """返回后端服务健康状态与端口隔离信息。"""
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "port": settings.port,
        "data_root": str(storage_manager.data_root),
        "active_processes": process_supervisor.active_count,
    }
