"""SQLAlchemy 2.0 声明式基类与通用时间辅助。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase


def utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """全部 ORM 模型的共同基类。"""
