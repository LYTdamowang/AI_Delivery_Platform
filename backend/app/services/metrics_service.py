"""交付效能度量聚合服务（MetricsService，M5-T4）。"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from app.core.database import db_manager
from app.models import ActionInboxItem, AgentRun, Project, Task, Template, VerificationRun


def _compute_metrics_for_projects(project_ids: list[int] | None = None) -> dict[str, Any]:
    with db_manager.session() as db:
        pq = db.query(Project)
        tq = db.query(Task)
        rq = db.query(AgentRun)
        vq = db.query(VerificationRun)
        iq = db.query(ActionInboxItem)
        if project_ids is not None:
            pq = pq.filter(Project.id.in_(project_ids))
            tq = tq.filter(Task.project_id.in_(project_ids))
            rq = rq.filter(AgentRun.project_id.in_(project_ids))
            vq = vq.filter(VerificationRun.project_id.in_(project_ids))
            iq = iq.filter(ActionInboxItem.project_id.in_(project_ids))

        projects = pq.all()
        tasks = tq.all()
        runs = rq.all()
        verifications = vq.all()
        inbox_items = iq.all()
        tpl_total = db.query(Template).count()

    total_projects = len(projects)
    completed_projects = sum(1 for p in projects if p.lifecycle_status == "completed" or (p.current_phase == "delivery" and any(t.project_id == p.id and t.status == "completed" for t in tasks)))
    template_reused_projects = sum(1 for p in projects if p.template_id is not None)
    template_reuse_rate = round(template_reused_projects / total_projects, 4) if total_projects else 0.0

    # 首次验证通过率
    first_pass = sum(1 for v in verifications if v.status == "passed")
    first_pass_rate = round(first_pass / len(verifications), 4) if verifications else 0.0

    rework_count = sum(1 for t in tasks if t.parent_revision_of is not None or t.qa_round > 0)
    human_interventions = len(inbox_items)

    # 交付耗时（分钟）
    durations_min: list[float] = []
    for p in projects:
        if p.completed_at and p.created_at:
            durations_min.append(max(0.0, (p.completed_at - p.created_at).total_seconds() / 60.0))
    avg_cycle_minutes = round(sum(durations_min) / len(durations_min), 2) if durations_min else 0.0

    # Token 分布（按角色）
    tokens_by_role: dict[str, dict[str, int]] = defaultdict(lambda: {"input": 0, "output": 0, "total": 0})
    total_in = total_out = 0
    for r in runs:
        ri, ro = int(r.input_tokens or 0), int(r.output_tokens or 0)
        total_in += ri
        total_out += ro
        bucket = tokens_by_role[r.agent_role]
        bucket["input"] += ri
        bucket["output"] += ro
        bucket["total"] += ri + ro

    return {
        "total_projects": total_projects,
        "completed_projects": completed_projects,
        "total_tasks": len(tasks),
        "completed_tasks": sum(1 for t in tasks if t.status == "completed"),
        "human_interventions": human_interventions,
        "first_pass_rate": first_pass_rate,
        "rework_count": rework_count,
        "template_reuse_rate": template_reuse_rate,
        "templates_available": tpl_total,
        "avg_cycle_minutes": avg_cycle_minutes,
        "total_input_tokens": total_in,
        "total_output_tokens": total_out,
        "total_tokens": total_in + total_out,
        "tokens_by_role": dict(tokens_by_role),
    }


def get_global_metrics() -> dict[str, Any]:
    return _compute_metrics_for_projects(None)


def get_project_metrics(project_id: int) -> dict[str, Any]:
    with db_manager.session() as db:
        if db.get(Project, project_id) is None:
            raise LookupError(f"项目不存在: {project_id}")
    return {"project_id": project_id, **_compute_metrics_for_projects([project_id])}
