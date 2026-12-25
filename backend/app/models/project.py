"""项目与多技术组件 ORM 模型（projects / project_components）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utc_now


class Project(Base):
    """受管客户项目主表。"""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    current_phase: Mapped[str] = mapped_column(String(32), nullable=False, default="requirements")
    autonomy_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="auto_pilot")
    showcase_profile: Mapped[str] = mapped_column(String(32), nullable=False, default="web_app")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    repo_rel_path: Mapped[str] = mapped_column(String(500), nullable=False)
    template_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("templates.id", ondelete="SET NULL"), nullable=True
    )
    remote_git_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectComponent(Base):
    """项目内异构技术组件表（对应 .delivery/toolchain.yaml）。"""

    __tablename__ = "project_components"
    __table_args__ = (
        UniqueConstraint("project_id", "component_key", name="uq_component_project_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    component_key: Mapped[str] = mapped_column(String(100), nullable=False)
    work_dir: Mapped[str] = mapped_column(String(500), nullable=False, default=".")
    language: Mapped[str] = mapped_column(String(64), nullable=False)
    framework: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    env_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    toolchain_spec: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
