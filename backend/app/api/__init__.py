"""API 路由汇总注册。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api import health, stream, system

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(system.router, tags=["system"])
api_router.include_router(stream.router, tags=["events"])
