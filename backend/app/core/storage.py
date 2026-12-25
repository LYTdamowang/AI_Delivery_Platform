"""物理隔离 DATA_ROOT 存储管理器（FR-02 / P-06）。

解析优先级：
1. 环境变量 AI_DELIVERY_DATA_ROOT（开发者可选覆盖，source="env"）
2. bootstrap.json 持久化配置（由前端设置页写入，source="bootstrap"）
3. 跨平台零配置默认（Windows 同盘兄弟目录 AI_Delivery_Data，POSIX ~/.ai-delivery-platform）

安全护栏：
- 禁止将 DATA_ROOT 设在平台源码仓库内部，也禁止包含平台源码仓库（防嵌套与 Git 穿透）
- 存在运行中任务或受管进程时锁定切换（HTTP 409）
- 数据库内仅保存相对 POSIX 路径，不硬编码盘符
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.config import PLATFORM_REPO_ROOT, settings

REQUIRED_SUBDIRS: tuple[str, ...] = (
    "db",
    "runtime/runs",
    "runtime/context_index",
    "runtime/verification",
    "runtime/quarantine",
    "runtime/exports",
    "assets/templates",
    "assets/policies",
    "worktrees",
    "repos",
)


class StorageValidationError(ValueError):
    """DATA_ROOT 路径不合法或违反防嵌套约束（映射 HTTP 422）。"""


class StorageLockedError(RuntimeError):
    """存在运行中任务，当前禁止热切 DATA_ROOT（映射 HTTP 409）。"""


@dataclass(frozen=True)
class ResolvedDataRoot:
    """DATA_ROOT 解析结果。"""

    path: Path
    source: str  # "env" | "bootstrap" | "default"


def default_bootstrap_path() -> Path:
    """返回跨平台 bootstrap.json 文件路径。"""
    if settings.ai_delivery_bootstrap_file:
        return Path(settings.ai_delivery_bootstrap_file).expanduser().resolve()
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        return (base / "ai-delivery-platform" / "bootstrap.json").resolve()
    return (Path.home() / ".config" / "ai-delivery-platform" / "bootstrap.json").resolve()


def _default_data_root() -> Path:
    """跨平台零配置默认 DATA_ROOT。"""
    if os.name == "nt":
        sibling = PLATFORM_REPO_ROOT.parent / "AI_Delivery_Data"
        try:
            if sibling.parent.exists() and os.access(sibling.parent, os.W_OK):
                return sibling.resolve()
        except OSError:
            pass
    return (Path.home() / ".ai-delivery-platform").resolve()


def validate_data_root(candidate: str | Path, repo_root: Path = PLATFORM_REPO_ROOT) -> Path:
    """校验 DATA_ROOT 路径合法性与防嵌套约束（P-06）。"""
    raw = str(candidate).strip()
    if not raw:
        raise StorageValidationError("DATA_ROOT 路径不能为空")
    try:
        resolved = Path(raw).expanduser().resolve()
    except (OSError, ValueError) as exc:
        raise StorageValidationError(f"无效路径: {exc}") from exc

    repo_resolved = repo_root.resolve()
    if resolved == repo_resolved:
        raise StorageValidationError(
            f"禁止将 DATA_ROOT 设为平台源码仓库本身（{repo_resolved}）"
        )
    if resolved.is_relative_to(repo_resolved):
        raise StorageValidationError(
            f"禁止将 DATA_ROOT 嵌套进平台源码仓库内部（{repo_resolved}），以防 Git 穿透"
        )
    if repo_resolved.is_relative_to(resolved):
        raise StorageValidationError(
            f"禁止将 DATA_ROOT 设为包含平台源码仓库的父目录或盘符根目录（{resolved}）"
        )
    return resolved


def to_posix_rel(path: Path, base: Path) -> str:
    """将绝对或相对路径转为相对于 base 的 POSIX 路径（禁止硬编码盘符入库）。"""
    resolved_base = base.resolve()
    target = path.resolve() if path.is_absolute() else (resolved_base / path).resolve()
    try:
        return target.relative_to(resolved_base).as_posix()
    except ValueError as exc:
        raise StorageValidationError(f"路径 {target} 不在允许的根目录 {resolved_base} 内") from exc


def ensure_directories(root: Path) -> dict[str, bool]:
    """幂等创建 DATA_ROOT 下的全部标准子目录，返回各目录存在状态。"""
    health: dict[str, bool] = {}
    root.mkdir(parents=True, exist_ok=True)
    for rel in REQUIRED_SUBDIRS:
        sub = root / rel
        sub.mkdir(parents=True, exist_ok=True)
        health[rel] = sub.is_dir()
    return health


def _copy_missing_tree(src: Path, dst: Path) -> None:
    """将 src 目录下的文件拷贝到 dst（仅补齐目标缺失的文件，不覆盖已有数据）。"""
    if not src.is_dir():
        return
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


class StorageManager:
    """管理 DATA_ROOT 解析、子目录结构、磁盘状态与安全热切换。"""

    def __init__(
        self,
        bootstrap_file: Path | None = None,
        repo_root: Path = PLATFORM_REPO_ROOT,
    ) -> None:
        self._bootstrap_override = bootstrap_file
        self.repo_root = repo_root.resolve()
        self._active: ResolvedDataRoot | None = None

    @property
    def bootstrap_file(self) -> Path:
        return self._bootstrap_override.resolve() if self._bootstrap_override else default_bootstrap_path()

    def _read_bootstrap(self) -> dict:
        path = self.bootstrap_file
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_bootstrap(self, data_root: Path) -> None:
        path = self.bootstrap_file
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"data_root": str(data_root)}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def resolve_data_root(self) -> ResolvedDataRoot:
        """按 env > bootstrap.json > default 顺序解析并校验 DATA_ROOT。"""
        env_val = os.environ.get("AI_DELIVERY_DATA_ROOT") or settings.ai_delivery_data_root
        if env_val and env_val.strip():
            return ResolvedDataRoot(
                path=validate_data_root(env_val, self.repo_root),
                source="env",
            )
        boot = self._read_bootstrap()
        boot_val = boot.get("data_root")
        if isinstance(boot_val, str) and boot_val.strip():
            return ResolvedDataRoot(
                path=validate_data_root(boot_val, self.repo_root),
                source="bootstrap",
            )
        return ResolvedDataRoot(
            path=validate_data_root(_default_data_root(), self.repo_root),
            source="default",
        )

    @property
    def active(self) -> ResolvedDataRoot:
        if self._active is None:
            resolved = self.resolve_data_root()
            ensure_directories(resolved.path)
            self._active = resolved
        return self._active

    @property
    def data_root(self) -> Path:
        return self.active.path

    @property
    def db_path(self) -> Path:
        return self.data_root / "db" / "platform.sqlite3"

    @property
    def repos_dir(self) -> Path:
        return self.data_root / "repos"

    @property
    def worktrees_dir(self) -> Path:
        return self.data_root / "worktrees"

    @property
    def runs_dir(self) -> Path:
        return self.data_root / "runtime" / "runs"

    @property
    def quarantine_dir(self) -> Path:
        return self.data_root / "runtime" / "quarantine"

    def initialize(self) -> ResolvedDataRoot:
        """启动时强制解析并建立全部子目录。"""
        resolved = self.resolve_data_root()
        ensure_directories(resolved.path)
        self._active = resolved
        return resolved

    def get_status(self, *, locked_by_running_tasks: bool = False) -> dict:
        """返回供设置页展示的存储与磁盘状态。"""
        cur = self.active
        health = {rel: (cur.path / rel).is_dir() for rel in REQUIRED_SUBDIRS}
        try:
            usage = shutil.disk_usage(cur.path)
            disk = {
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
            }
        except OSError:
            disk = {"total_bytes": 0, "used_bytes": 0, "free_bytes": 0}
        return {
            "data_root": str(cur.path),
            "source": cur.source,
            "bootstrap_file": str(self.bootstrap_file),
            "platform_repo_root": str(self.repo_root),
            "locked_by_running_tasks": locked_by_running_tasks,
            "disk": disk,
            "directories": health,
        }

    def switch_data_root(
        self,
        new_root_str: str,
        *,
        migrate_existing: bool = True,
        has_running_tasks_fn: Callable[[], bool] | None = None,
        on_before_switch_fn: Callable[[], None] | None = None,
        on_after_switch_fn: Callable[[Path], None] | None = None,
    ) -> dict:
        """安全切换 DATA_ROOT：锁检查 → 路径防嵌套校验 → 可选迁移 → 写 bootstrap.json → 重绑引擎。"""
        if has_running_tasks_fn and has_running_tasks_fn():
            raise StorageLockedError("当前有正在执行的任务或受管进程，请暂停或等待完成后再切换存储根目录")

        new_root = validate_data_root(new_root_str, self.repo_root)
        old_root = self.data_root
        ensure_directories(new_root)

        if on_before_switch_fn:
            on_before_switch_fn()

        if migrate_existing and new_root != old_root:
            for folder in ("db", "repos", "assets"):
                _copy_missing_tree(old_root / folder, new_root / folder)

        self._write_bootstrap(new_root)
        self._active = ResolvedDataRoot(path=new_root, source="bootstrap")

        if on_after_switch_fn:
            on_after_switch_fn(new_root)

        return self.get_status(locked_by_running_tasks=False)


storage_manager = StorageManager()
