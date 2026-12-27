"""平台侧自定义 API Profile 管理（隔离存储于 DATA_ROOT/db/codex_api_profiles.json）。

安全原则：
- API Key 仅落盘于仓库外物理隔离目录 DATA_ROOT/db/，严禁写入平台源码仓库或 Git；
- 对外 API 响应、事件与日志一律只返回脱敏后的 `api_key_masked` 与 `has_api_key`，
  绝不回传明文 `api_key`；
- 明文 `api_key` 仅通过内部函数 `get_api_profile_secret()` 注入 Codex 子进程环境变量。
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.storage import storage_manager

_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def _profiles_path() -> Path:
    return (storage_manager.data_root / "db" / "codex_api_profiles.json").resolve()


def mask_secret(key: str) -> str:
    """将 API Key 脱敏为 `sk-****abcd` 形式。"""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    prefix = cleaned[:3] if cleaned.startswith("sk-") else cleaned[:2]
    return f"{prefix}****{cleaned[-4:]}"


def _read_raw_profiles() -> list[dict[str, Any]]:
    path = _profiles_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict) and x.get("id")]
    except (OSError, ValueError):
        pass
    return []


def _write_raw_profiles(items: list[dict[str, Any]]) -> None:
    path = _profiles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _to_public(item: dict[str, Any]) -> dict[str, Any]:
    raw_key = str(item.get("api_key") or "")
    return {
        "id": str(item.get("id") or ""),
        "name": str(item.get("name") or ""),
        "base_url": str(item.get("base_url") or ""),
        "model": str(item.get("model") or ""),
        "wire_api": str(item.get("wire_api") or "responses"),
        "has_api_key": bool(raw_key.strip()),
        "api_key_masked": mask_secret(raw_key),
        "updated_at": item.get("updated_at"),
    }


def list_api_profiles() -> list[dict[str, Any]]:
    """返回全部脱敏后的平台自定义 API Profile 清单。"""
    return [_to_public(it) for it in _read_raw_profiles()]


def get_api_profile_secret(profile_id: str) -> dict[str, Any] | None:
    """内部专用：按 ID 获取含明文 api_key 的配置，仅用于子进程 env 注入。"""
    pid = (profile_id or "").strip()
    if not pid:
        return None
    for item in _read_raw_profiles():
        if str(item.get("id")) == pid:
            return dict(item)
    return None


def _normalize_id(raw_id: str | None, name: str) -> str:
    if raw_id and raw_id.strip():
        cleaned = raw_id.strip()
        if not _ID_RE.match(cleaned):
            raise ValueError("profile id 仅允许字母、数字、点、下划线与连字符（最长 64）")
        return cleaned
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()[:24]
    return f"{slug}-{uuid.uuid4().hex[:6]}" if slug else f"api-{uuid.uuid4().hex[:8]}"


def upsert_api_profile(payload: dict[str, Any]) -> dict[str, Any]:
    """新建或更新平台自定义 API Profile（编辑时 api_key 留空则保留原密钥）。"""
    name = str(payload.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("名称不能为空且最长 80 字符")

    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise ValueError("Base URL 必须以 http:// 或 https:// 开头")

    model = str(payload.get("model") or "").strip()
    if len(model) > 128:
        raise ValueError("model 最长 128 字符")

    wire_api = str(payload.get("wire_api") or "responses").strip() or "responses"
    if wire_api != "responses":
        raise ValueError("Codex CLI 0.180+ 要求 wire_api 固定为 'responses'")

    raw_items = _read_raw_profiles()
    pid = _normalize_id(payload.get("id"), name)
    existing_idx = next((i for i, x in enumerate(raw_items) if str(x.get("id")) == pid), None)
    incoming_key = payload.get("api_key")

    if existing_idx is not None:
        old = raw_items[existing_idx]
        final_key = str(incoming_key).strip() if incoming_key not in (None, "") else str(old.get("api_key") or "")
        record = {
            "id": pid,
            "name": name,
            "base_url": base_url,
            "api_key": final_key,
            "model": model,
            "wire_api": "responses",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        raw_items[existing_idx] = record
    else:
        final_key = str(incoming_key or "").strip()
        if not final_key:
            raise ValueError("新建 API Profile 时必须填写 API Key")
        record = {
            "id": pid,
            "name": name,
            "base_url": base_url,
            "api_key": final_key,
            "model": model,
            "wire_api": "responses",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        raw_items.append(record)

    _write_raw_profiles(raw_items)
    return _to_public(record)


def delete_api_profile(profile_id: str) -> bool:
    """按 ID 删除平台 API Profile。"""
    pid = (profile_id or "").strip()
    raw_items = _read_raw_profiles()
    remaining = [x for x in raw_items if str(x.get("id")) != pid]
    if len(remaining) == len(raw_items):
        return False
    _write_raw_profiles(remaining)
    return True
