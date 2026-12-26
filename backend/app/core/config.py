"""平台基础配置（端口隔离与可选环境变量覆盖）。

日常使用无需创建 .env 文件；DATA_ROOT 默认由 StorageManager 跨平台自动适配，
或通过前端「系统设置 → 存储与工作区」写入 bootstrap.json。
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py → 上溯 3 层为平台源码仓库根目录
PLATFORM_REPO_ROOT = Path(__file__).resolve().parents[3]


class PlatformSettings(BaseSettings):
    """平台运行时配置（Pydantic v2）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="AI Delivery Platform")
    app_version: str = Field(default="2.0.0-m4")
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=18900)
    cors_origins: list[str] = Field(
        default=["http://127.0.0.1:18901", "http://localhost:18901"]
    )
    preview_port_start: int = Field(default=20000)
    preview_port_end: int = Field(default=29999)

    # 开发者可选命令行覆盖；日常留空交由 StorageManager 管理
    ai_delivery_data_root: str | None = Field(default=None)
    ai_delivery_bootstrap_file: str | None = Field(default=None)


settings = PlatformSettings()
