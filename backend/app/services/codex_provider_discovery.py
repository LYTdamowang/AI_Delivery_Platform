"""Codex 第三方 API Provider 只读发现器（基于标准库 tomllib）。

严格遵循零密钥落盘原则：
- 仅读取 `~/.codex/config.toml` 中的顶层 `model`、`model_provider`、`profiles` 与
  `[model_providers.<id>]` 的非敏感元数据（`name` / `base_url` / `wire_api` / `env_key`）；
- 严禁读取或返回 `api_key`、`bearer_token`、`http_headers`、`shell_environment_policy` 等敏感字段；
- 绝不修改或覆写用户的 `~/.codex/config.toml`。
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

SAMPLE_CONFIG_TOML = """# 示例：在 ~/.codex/config.toml 中添加第三方 API Provider（密钥仅存系统环境变量）
model_provider = "deepseek"
model = "deepseek-chat"

[model_providers.deepseek]
name = "DeepSeek API"
base_url = "https://api.deepseek.com/v1"
env_key = "DEEPSEEK_API_KEY"
wire_api = "chat"

# 如需兼容 Responses API（例如 OpenRouter / 自定义网关），可将 wire_api 设为 "responses"
[model_providers.openrouter]
name = "OpenRouter"
base_url = "https://openrouter.ai/api/v1"
env_key = "OPENROUTER_API_KEY"
wire_api = "responses"
"""


def default_codex_config_path() -> Path:
    """定位本机 CODEX_HOME/config.toml（默认 ~/.codex/config.toml）。"""
    codex_home = os.environ.get("CODEX_HOME", "").strip()
    base = Path(codex_home) if codex_home else (Path.home() / ".codex")
    return base / "config.toml"


def _builtin_openai_provider() -> dict[str, Any]:
    return {
        "id": "openai",
        "name": "OpenAI / ChatGPT 官方默认",
        "base_url": "",
        "wire_api": "responses",
        "env_key": "OPENAI_API_KEY",
        "env_key_present": bool(os.environ.get("OPENAI_API_KEY")),
        "is_builtin": True,
    }


def discover_codex_providers(config_path: Path | None = None) -> dict[str, Any]:
    """只读解析 Codex 配置文件，返回安全脱敏的 Provider 与 Profile 清单。"""
    path = config_path if config_path is not None else default_codex_config_path()
    result: dict[str, Any] = {
        "config_path": str(path),
        "exists": path.is_file(),
        "default_model": "",
        "default_provider": "openai",
        "providers": [_builtin_openai_provider()],
        "profiles": [],
        "sample_toml": SAMPLE_CONFIG_TOML,
    }
    if not path.is_file():
        return result

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        result["parse_error"] = str(exc)
        return result

    if not isinstance(data, dict):
        return result

    raw_model = data.get("model")
    if isinstance(raw_model, str):
        result["default_model"] = raw_model.strip()
    raw_provider = data.get("model_provider")
    if isinstance(raw_provider, str) and raw_provider.strip():
        result["default_provider"] = raw_provider.strip()

    providers: list[dict[str, Any]] = [_builtin_openai_provider()]
    raw_providers = data.get("model_providers")
    if isinstance(raw_providers, dict):
        for pid, entry in raw_providers.items():
            if not isinstance(pid, str) or not pid.strip() or not isinstance(entry, dict):
                continue
            clean_id = pid.strip()
            if clean_id.lower() == "openai":
                continue
            env_key = str(entry.get("env_key") or "").strip()
            providers.append(
                {
                    "id": clean_id,
                    "name": str(entry.get("name") or clean_id).strip(),
                    "base_url": str(entry.get("base_url") or "").strip(),
                    "wire_api": str(entry.get("wire_api") or "responses").strip(),
                    "env_key": env_key,
                    "env_key_present": bool(env_key and os.environ.get(env_key)),
                    "is_builtin": False,
                }
            )
    result["providers"] = providers

    profiles: list[dict[str, str]] = []
    raw_profiles = data.get("profiles")
    if isinstance(raw_profiles, dict):
        for pname, pentry in raw_profiles.items():
            if not isinstance(pname, str) or not isinstance(pentry, dict):
                continue
            profiles.append(
                {
                    "name": pname.strip(),
                    "model": str(pentry.get("model") or "").strip(),
                    "model_provider": str(pentry.get("model_provider") or "").strip(),
                }
            )
    result["profiles"] = profiles
    return result
