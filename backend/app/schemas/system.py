"""系统存储配置与宿主机环境诊断 Schema。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class DiskUsage(BaseModel):
    """磁盘容量统计（字节）。"""

    total_bytes: int
    used_bytes: int
    free_bytes: int


class StorageStatusRead(BaseModel):
    """DATA_ROOT 状态响应。"""

    data_root: str
    source: str  # env | bootstrap | default
    bootstrap_file: str
    platform_repo_root: str
    locked_by_running_tasks: bool
    disk: DiskUsage
    directories: dict[str, bool]


class StorageSwitchRequest(BaseModel):
    """切换 DATA_ROOT 请求。"""

    data_root: str = Field(..., min_length=1)
    migrate_existing: bool = True


class ToolProbeRead(BaseModel):
    """单个工具链探测结果。"""

    tool: str
    available: bool
    version: str = ""
    resolved_path: str = ""
    guidance: str = ""


class EnvironmentReportRead(BaseModel):
    """宿主机运行环境诊断报告。"""

    os_name: str
    os_release: str
    platform_tag: str
    tools: list[ToolProbeRead]
