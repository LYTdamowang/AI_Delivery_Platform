"""Codex 运行时配置、双模式鉴权（OAuth / 自定义 API Profile）、连通测试与额度 API。"""

from __future__ import annotations

import tempfile

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.executors.codex_app_server import CodexAppServerExecutor
from app.services.codex_api_profiles import (
    delete_api_profile,
    list_api_profiles,
    upsert_api_profile,
)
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
    connection_mode: str | None = None
    api_source: str | None = None
    active_profile_id: str | None = None
    model_provider: str | None = None
    model: str | None = None


class ApiProfileUpsertRequest(BaseModel):
    id: str | None = None
    name: str
    base_url: str
    api_key: str | None = None
    model: str = ""
    wire_api: str = "responses"
    activate: bool = True


async def _full_payload(cfg: dict) -> dict:
    status = await check_cli_status(cfg["cli_path"])
    return {
        **cfg,
        "status": status,
        "discovery": discover_codex_providers(),
        "profiles": list_api_profiles(),
    }


@router.get("")
async def get_codex_settings() -> dict:
    return await _full_payload(load_codex_settings())


@router.put("")
async def update_codex_settings(payload: CodexSettingsUpdate) -> dict:
    try:
        cfg = save_codex_settings(payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _full_payload(cfg)


@router.post("/profiles")
async def save_api_profile(payload: ApiProfileUpsertRequest) -> dict:
    try:
        profile = upsert_api_profile(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if payload.activate:
        cfg = save_codex_settings(
            {
                "connection_mode": "custom_api",
                "api_source": "platform_profile",
                "active_profile_id": profile["id"],
            }
        )
    else:
        cfg = load_codex_settings()
    return {"profile": profile, "settings": await _full_payload(cfg)}


@router.delete("/profiles/{profile_id}")
async def remove_api_profile(profile_id: str) -> dict:
    ok = delete_api_profile(profile_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API Profile 不存在")
    cfg = load_codex_settings()
    if cfg.get("active_profile_id") == profile_id:
        cfg = save_codex_settings({"active_profile_id": ""})
    return {"deleted": True, "settings": await _full_payload(cfg)}


@router.post("/oauth/login")
async def start_oauth_login() -> dict:
    cfg = load_codex_settings()
    executor = CodexAppServerExecutor(cli_path=cfg["cli_path"])
    with tempfile.TemporaryDirectory(prefix="codex_oauth_") as tmpdir:
        return await executor.start_chatgpt_oauth_login(tmpdir)


@router.post("/oauth/logout")
async def run_oauth_logout() -> dict:
    cfg = load_codex_settings()
    executor = CodexAppServerExecutor(cli_path=cfg["cli_path"])
    with tempfile.TemporaryDirectory(prefix="codex_oauth_") as tmpdir:
        res = await executor.logout_account(tmpdir)
    return {**res, "settings": await _full_payload(cfg)}


@router.post("/test")
async def run_codex_test(run_ping: bool = Query(default=False)) -> dict:
    return await test_connection(run_ping=run_ping)


@router.get("/quota")
async def read_codex_quota() -> dict:
    return await get_quota_summary()
