"""AI Delivery Platform V2.0 FastAPI 主入口（默认监听 127.0.0.1:18900）。"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.core.config import settings
from app.core.database import db_manager
from app.core.storage import storage_manager
from app.services.event_bus import event_bus
from app.services.policy_manager import seed_default_policies
from app.services.process_supervisor import process_supervisor
from app.services.resource_scheduler import reconcile_on_startup, resource_scheduler
from app.services.template_manager import seed_builtin_templates


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """启动初始化隔离目录、迁移、内置种子与崩溃对账；停机优雅关闭 SSE 流与受管进程树。"""
    event_bus.reset()
    resolved = storage_manager.initialize()
    db_manager.bind(storage_manager.db_path)
    db_manager.run_migrations()
    seed_builtin_templates()
    seed_default_policies()
    reconcile_on_startup()
    resource_scheduler.start()
    event_bus.publish(
        "system.started",
        f"平台后端启动（端口 {settings.port}，DATA_ROOT={resolved.path}）",
        actor="platform",
        why_reason="服务生命周期启动",
        next_action="就绪等待指令与实时事件订阅",
        details={"source": resolved.source, "version": settings.app_version},
    )
    try:
        yield
    finally:
        resource_scheduler.stop()
        event_bus.shutdown()
        process_supervisor.shutdown_all()
        db_manager.dispose()


def create_app() -> FastAPI:
    """构建 FastAPI 应用实例。"""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
