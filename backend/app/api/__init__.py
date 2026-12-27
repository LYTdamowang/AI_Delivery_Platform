"""API 路由汇总注册。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api import (
    artifacts,
    assets,
    codex_settings,
    conversation,
    delivery,
    health,
    inbox,
    pipeline,
    projects,
    runs,
    stream,
    system,
    tasks,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(system.router, tags=["system"])
api_router.include_router(codex_settings.router, tags=["codex"])
api_router.include_router(inbox.router, tags=["inbox"])
api_router.include_router(projects.router, tags=["projects"])
api_router.include_router(conversation.router, tags=["conversation"])
api_router.include_router(pipeline.router, tags=["pipeline"])
api_router.include_router(tasks.router, tags=["tasks"])
api_router.include_router(artifacts.router, tags=["artifacts"])
api_router.include_router(assets.router, tags=["assets"])
api_router.include_router(delivery.router, tags=["delivery"])
api_router.include_router(runs.router, tags=["runs"])
api_router.include_router(stream.router, tags=["events"])
