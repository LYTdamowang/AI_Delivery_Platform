"""Codex 运行时配置、第三方 Provider 只读发现、连通测试与额度看板 API（FR-05）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.codex_provider_discovery import discover_codex_providers
from app.services.codex_settings import (
    check_cli_status,
    get_quota_summary,
    load_codex_settings,
    save_codex_settings,
    test_connection,
)

router = APIRouter(prefix="/settings/codex")


class CodexSettingsUpdate(BaseModel):
    executor: str | None = None
    cli_path: str | None = None
    approval_policy: str | None = None
    max_concurrency: int | None = None
    model_provider: str | None = None
    model: str | None = None


@router.get("")
async def get_codex_settings() -> dict:
    cfg = load_codex_settings()
    status = await check_cli_status(cfg["cli_path"])
    return {**cfg, "status": status, "discovery": discover_codex_providers()}


@router.put("")
async def update_codex_settings(payload: CodexSettingsUpdate) -> dict:
    try:
        cfg = save_codex_settings(payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    status = await check_cli_status(cfg["cli_path"])
    return {**cfg, "status": status, "discovery": discover_codex_providers()}


@router.post("/test")
async def run_codex_test(run_ping: bool = Query(default=False)) -> dict:
    return await test_connection(run_ping=run_ping)


@router.get("/quota")
async def read_codex_quota() -> dict:
    return await get_quota_summary()
