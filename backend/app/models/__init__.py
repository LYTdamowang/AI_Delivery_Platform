"""ORM 模型统一导出（确保 Alembic metadata 识别全部 11 张表）。"""

from app.models.assets import Policy, Template
from app.models.base import Base
from app.models.project import Project, ProjectComponent
from app.models.workflow import (
    ActionInboxItem,
    AgentRun,
    Artifact,
    ArtifactVersion,
    Event,
    Task,
    VerificationRun,
)

__all__ = [
    "Base",
    "Project",
    "ProjectComponent",
    "Task",
    "AgentRun",
    "Artifact",
    "ArtifactVersion",
    "VerificationRun",
    "ActionInboxItem",
    "Event",
    "Template",
    "Policy",
]
