"""单脑 6 阶段流水线编排器（PipelineCoordinator，M2-T1 / P-13 / P-14）。

核心职责：
- 统一管理 6 阶段任务图推进：`requirements → architecture → prototype → implementation → verification → delivery`；
- 三级巡航模式：默认 `auto_pilot`（仅在阻塞盲区/高危审批/冲突/熔断/终验挂起）、`milestone_gated`、`step_by_step`；
- 终验增量返修派生带 `parent_revision_of` 的新 `Revision Task`，严禁回退已 `completed` 任务（P-13）；
- 通过 `MergeEngine` 统一执行 Scope 自动愈合（P-11）、Pre-merge Rebase（P-12）与 Tree Hash 打回拦截（P-14）。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.executors import ExecutionRequest, ExecutionStatus, get_executor
from app.models import ActionInboxItem, AgentRun, Project, Task
from app.services.codex_settings import load_codex_settings
from app.services.context_engine import assemble_context
from app.services.dag_scheduler import (
    import_dag_tasks,
    load_tasks_json,
    promote_ready_tasks,
    select_non_overlapping_batch,
)
from app.services.event_bus import event_bus
from app.services.merge_engine import (
    check_rework_substance,
    evaluate_scope_and_heal,
    merge_task_worktree,
)
from app.services.pipeline_artifacts import (
    PHASES,
    default_phase_tasks,
    materialize_mock_worktree_output,
)
from app.services.run_logger import append_run_log, run_log_rel_path
from app.services.worktree_guard import worktree_guard


class PipelineCoordinator:
    """单脑 6 阶段流水线协调器（支持后台异步运行与测试同步推进）。"""

    def __init__(self) -> None:
        self._bg_tasks: dict[int, asyncio.Task[Any]] = {}
        self._paused_projects: set[int] = set()
        self._steer_notes: dict[int, list[str]] = {}

    def queue_steer(self, task_id: int, instruction: str) -> list[str]:
        """缓存运行中/下一轮续跑的实时插话纠偏指令。"""
        note = instruction.strip()
        if not note:
            return self._steer_notes.get(task_id, [])
        items = self._steer_notes.setdefault(task_id, [])
        items.append(note)
        return list(items)

    def ensure_seeded_tasks(self, project_id: int) -> None:
        """若项目尚无任务，初始化 6 阶段骨架 DAG（严格走拓扑导入）。"""
        with db_manager.session() as db:
            proj = db.get(Project, project_id)
            if proj is None:
                raise LookupError(f"项目不存在: {project_id}")
            has_tasks = db.query(Task.id).filter(Task.project_id == project_id).first() is not None
            db.expunge(proj)
        if not has_tasks:
            import_dag_tasks(project_id, {"version": 1, "tasks": default_phase_tasks(proj)})

    def _sync_current_phase(self, project_id: int) -> str:
        """由唯一任务图状态派生 projects.current_phase。"""
        with db_manager.session() as db:
            proj = db.get(Project, project_id)
            if proj is None:
                return "requirements"
            tasks = db.query(Task).filter(Task.project_id == project_id).all()
            if not tasks:
                return proj.current_phase
            current = "delivery"
            for ph in PHASES:
                ph_tasks = [t for t in tasks if t.phase == ph]
                if ph_tasks and any(t.status != "completed" for t in ph_tasks):
                    current = ph
                    break
            proj.current_phase = current
            db.commit()
            return current

    def _has_open_blocking_inbox(self, project_id: int) -> bool:
        with db_manager.session() as db:
            return (
                db.query(ActionInboxItem.id)
                .filter(
                    ActionInboxItem.project_id == project_id,
                    ActionInboxItem.status == "open",
                    ActionInboxItem.item_type.in_(
                        ("clarification", "approval", "scope_conflict", "circuit_breaker")
                    ),
                )
                .first()
                is not None
            )

    def pause_project(self, project_id: int) -> dict[str, Any]:
        self._paused_projects.add(project_id)
        bg = self._bg_tasks.pop(project_id, None)
        if bg and not bg.done():
            bg.cancel()
        with db_manager.session() as db:
            proj = db.get(Project, project_id)
            if proj is not None:
                proj.lifecycle_status = "paused"
                db.commit()
        event_bus.publish("pipeline.paused", f"项目 #{project_id} 流水线已暂停（保留 Worktree 与进度）", project_id=project_id, actor="human", why_reason="用户请求暂停调度", next_action="点击恢复启动可继续推进")
        return {"project_id": project_id, "lifecycle_status": "paused"}

    def start_background(self, project_id: int, executor_kind: str | None = None) -> None:
        self._paused_projects.discard(project_id)
        with db_manager.session() as db:
            proj = db.get(Project, project_id)
            if proj is None:
                raise LookupError(f"项目不存在: {project_id}")
            proj.lifecycle_status = "active"
            db.commit()
        existing = self._bg_tasks.get(project_id)
        if existing and not existing.done():
            return
        self._bg_tasks[project_id] = asyncio.create_task(self.run_until_idle(project_id, executor_kind=executor_kind))

    async def run_until_idle(
        self,
        project_id: int,
        *,
        executor_kind: str | None = None,
        max_steps: int = 20,
    ) -> dict[str, Any]:
        """推进项目流水线直至全部完成、遇到人工挂起卡点或达到单轮步数上限。"""
        self._paused_projects.discard(project_id)
        self.ensure_seeded_tasks(project_id)
        executed: list[dict[str, Any]] = []
        stop_reason = "idle"

        for _ in range(max_steps):
            if project_id in self._paused_projects:
                stop_reason = "paused"
                break
            if self._has_open_blocking_inbox(project_id):
                stop_reason = "waiting_inbox"
                break

            promote_ready_tasks(project_id)
            current_phase = self._sync_current_phase(project_id)

            with db_manager.session() as db:
                proj = db.get(Project, project_id)
                if proj is None:
                    stop_reason = "not_found"
                    break
                ready = db.query(Task).filter(Task.project_id == project_id, Task.status == "ready").all()
                running = db.query(Task).filter(Task.project_id == project_id, Task.status == "running").all()
                all_tasks = db.query(Task).filter(Task.project_id == project_id).all()
                db.expunge_all()

            if not ready:
                if all_tasks and all(t.status == "completed" for t in all_tasks):
                    stop_reason = "all_completed"
                elif any(t.status == "awaiting_review" for t in all_tasks):
                    stop_reason = "awaiting_review"
                elif any(t.status == "failed" for t in all_tasks):
                    stop_reason = "failed"
                elif any(t.status == "blocked_quota" for t in all_tasks):
                    stop_reason = "blocked_quota"
                else:
                    stop_reason = "idle"
                break

            batch = select_non_overlapping_batch(ready, running, limit=1)
            if not batch:
                stop_reason = "scope_locked"
                break

            step_res = await self.execute_single_task(batch[0].id, executor_kind=executor_kind)
            executed.append(step_res)
            if step_res.get("status") in ("awaiting_review", "failed", "blocked_quota"):
                stop_reason = str(step_res["status"])
                break
            next_phase = self._sync_current_phase(project_id)
            if current_phase != next_phase:
                await self._try_seal_phase(project_id, current_phase)

        final_phase = self._sync_current_phase(project_id)
        return {
            "project_id": project_id,
            "current_phase": final_phase,
            "stop_reason": stop_reason,
            "executed_count": len(executed),
            "executed": executed,
        }

    async def execute_single_task(
        self, task_id: int, *, executor_kind: str | None = None
    ) -> dict[str, Any]:
        """在独立 Worktree 执行单个任务并走完整 Scope → Review/Merge 链路。"""
        cfg = load_codex_settings()
        exec_kind = executor_kind or cfg["executor"]
        executor = get_executor(exec_kind, cli_path=cfg["cli_path"])

        with db_manager.session() as db:
            task = db.get(Task, task_id)
            if task is None:
                raise LookupError(f"任务不存在: {task_id}")
            proj = db.get(Project, task.project_id)
            if proj is None:
                raise LookupError(f"项目不存在: {task.project_id}")

            repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
            wt_path, branch = worktree_guard.create_worktree(proj.id, task.id, repo_path)
            base_sha = task.base_commit_sha or worktree_guard.compute_tree_hash(wt_path, repo_path)[:12]
            last_run = db.query(AgentRun).filter(AgentRun.task_id == task.id, AgentRun.codex_thread_id.isnot(None)).order_by(AgentRun.id.desc()).first()
            resume_tid = last_run.codex_thread_id if last_run else None
            steer_items = self._steer_notes.pop(task.id, [])
            extra = "\n".join(f"[实时纠偏] {s}" for s in steer_items)
            ctx_obj = assemble_context(proj, phase=task.phase, role=task.role, task=task, extra_instructions=extra)

            task.status = "running"
            task.worktree_rel_path = to_posix_rel(wt_path, storage_manager.data_root)
            task.branch_name = branch
            if not task.base_commit_sha:
                task.base_commit_sha = "main"
            sandbox_mode = "read-only" if task.role == "qa_reviewer" else "workspace-write"
            run = AgentRun(project_id=proj.id, task_id=task.id, executor_kind=exec_kind, agent_role=task.role, sandbox_mode=sandbox_mode, status="running", policy_snapshot=ctx_obj.policy_snapshot, context_manifest=ctx_obj.context_manifest)
            db.add(run)
            db.flush()
            run.run_log_rel_path = run_log_rel_path(proj.id, run.id)
            run_id, pid, task_key, autonomy = run.id, proj.id, task.task_key, proj.autonomy_mode
            req_review = task.requires_review
            phase = task.phase
            db.commit()
            db.expunge(proj)
            db.expunge(task)

        append_run_log(pid, run_id, "info", "task.started", f"开始执行 {task_key} ({exec_kind})", {"base_ref": base_sha})
        event_bus.publish("task.started", f"开始执行任务 {task_key}：{task.title}", project_id=pid, task_id=task_id, agent_run_id=run_id, actor=task.role, why_reason=f"巡航模式={autonomy}，执行器={exec_kind}", next_action="在独立 Worktree 内执行并在完结后自动校验合并")

        result = await executor.execute(
            ExecutionRequest(run_id=run_id, project_id=pid, task_id=task_id, worktree_path=str(wt_path), prompt=ctx_obj.prompt, agent_role=task.role, sandbox_mode=sandbox_mode, approval_policy=cfg["approval_policy"], resume_thread_id=resume_tid, timeout_seconds=180.0)
        )

        # 离线 mock 演练模式：落盘合规阶段产物，仍走真实 Scope/Merge 状态机
        if exec_kind == "mock" and result.status == ExecutionStatus.COMPLETED:
            materialize_mock_worktree_output(proj, task, wt_path)

        with db_manager.session() as db:
            run_row = db.get(AgentRun, run_id)
            if run_row is not None:
                run_row.status = result.status.value
                run_row.codex_thread_id = result.thread_id
                run_row.codex_turn_id = result.turn_id
                run_row.input_tokens = result.input_tokens
                run_row.output_tokens = result.output_tokens
                run_row.error_message = result.error_message or None
                run_row.finished_at = datetime.now(UTC)
                db.commit()

        if result.status == ExecutionStatus.QUOTA_HIT:
            with db_manager.session() as db:
                t_row = db.get(Task, task_id)
                if t_row is not None:
                    t_row.status = "blocked_quota"
                    db.commit()
            return {"task_id": task_id, "task_key": task_key, "status": "blocked_quota"}

        if result.status != ExecutionStatus.COMPLETED:
            with db_manager.session() as db:
                t_row = db.get(Task, task_id)
                if t_row is not None:
                    t_row.status = "failed"
                    t_row.retry_count += 1
                    db.commit()
            return {"task_id": task_id, "task_key": task_key, "status": "failed", "error": result.error_message}

        # P-14：打回重做零改动硬拦截
        sub_ok, sub_reason = check_rework_substance(task_id)
        if not sub_ok:
            with db_manager.session() as db:
                t_row = db.get(Task, task_id)
                if t_row is not None:
                    t_row.status = "awaiting_review"
                    t_row.reject_reason = sub_reason
                    db.commit()
            return {"task_id": task_id, "task_key": task_key, "status": "awaiting_review", "reason": sub_reason}

        # P-11：范围校验与串行自动愈合
        scope_res = evaluate_scope_and_heal(task_id)
        if not scope_res["ok"]:
            return {"task_id": task_id, "task_key": task_key, "status": "awaiting_review", "conflicts": scope_res["conflicts"]}

        # 三级巡航模式决策：step_by_step / milestone_gated / delivery 终验
        needs_human = (
            autonomy == "step_by_step"
            or (autonomy == "milestone_gated" and req_review)
            or (phase == "delivery" and req_review)
        )
        if needs_human:
            with db_manager.session() as db:
                t_row = db.get(Task, task_id)
                if t_row is not None:
                    t_row.status = "awaiting_review"
                    item_type = "final_acceptance" if phase == "delivery" else "clarification"
                    db.add(
                        ActionInboxItem(
                            project_id=pid,
                            task_id=task_id,
                            agent_run_id=run_id,
                            item_type=item_type,
                            status="open",
                            title=f"{'终验确认' if phase == 'delivery' else '阶段审阅'}：{task_key}",
                            payload={"phase": phase, "task_key": task_key, "healed_files": scope_res["healed"]},
                        )
                    )
                    db.commit()
            event_bus.publish(
                "task.awaiting_review",
                f"任务 {task_key} 已完成校验，等待人工{'终验' if phase == 'delivery' else '审阅'}",
                project_id=pid,
                task_id=task_id,
                actor="PipelineCoordinator",
                why_reason=f"巡航档位={autonomy}, phase={phase}",
                next_action="在全局收件箱或双栏 Diff 评审视图通过、打回或提出增量返修",
            )
            return {"task_id": task_id, "task_key": task_key, "status": "awaiting_review"}

        # 自动合并（P-12 Pre-merge Rebase）
        merged = merge_task_worktree(task_id)
        if not merged.get("merged"):
            return {"task_id": task_id, "task_key": task_key, "status": "awaiting_review", "conflict": True}

        # architecture 阶段合并后若产出 tasks.json，校验并登记
        if phase == "architecture":
            tasks_json_path = repo_path / "docs" / "02-architecture" / "tasks.json"
            if tasks_json_path.is_file():
                try:
                    import_dag_tasks(pid, load_tasks_json(tasks_json_path))
                except ValueError:
                    pass

        return {"task_id": task_id, "task_key": task_key, "status": "completed", "merged_commit_sha": merged.get("merged_commit_sha")}

    async def _try_seal_phase(self, project_id: int, phase: str) -> None:
        """预留 M3 StageSealer 自动封板钩子（若未安装则安全跳过）。"""
        try:
            from app.services.stage_sealer import seal_phase
        except ImportError:
            return
        try:
            await seal_phase(project_id, phase)
        except Exception:
            pass

    def create_revision_task(
        self, project_id: int, feedback: str, *, parent_task_key: str | None = None
    ) -> dict[str, Any]:
        """终验一句话增量返修派生（P-13：严禁把已 completed 任务回退为 pending）。"""
        clean_feedback = feedback.strip()
        if not clean_feedback:
            raise ValueError("返修说明不能为空")
        with db_manager.session() as db:
            proj = db.get(Project, project_id)
            if proj is None:
                raise LookupError(f"项目不存在: {project_id}")
            anchor = parent_task_key
            if not anchor:
                last_done = (
                    db.query(Task)
                    .filter(Task.project_id == project_id, Task.status == "completed")
                    .order_by(Task.id.desc())
                    .first()
                )
                anchor = last_done.task_key if last_done else "delivery-pack"
            rev_key = f"rev-{uuid.uuid4().hex[:6]}"
            rev_task = Task(
                project_id=project_id,
                task_key=rev_key,
                phase="implementation",
                role="developer",
                title=f"增量返修：{clean_feedback[:80]}",
                status="ready",
                depends_on_ids=[],
                files_scope=["src/", "docs/", "artifacts/"],
                ac_refs=["AC-REV-1"],
                parent_revision_of=anchor,
                reject_reason=clean_feedback,
            )
            db.add(rev_task)
            db.commit()
            db.refresh(rev_task)
            data = {
                "id": rev_task.id,
                "task_key": rev_task.task_key,
                "parent_revision_of": rev_task.parent_revision_of,
                "status": rev_task.status,
                "title": rev_task.title,
            }
        event_bus.publish("revision.created", f"已派生增量返修任务 {rev_key}（关联原任务 {anchor}，P-13）", project_id=project_id, task_id=data["id"], actor="human", why_reason=clean_feedback, next_action="基于最新 main 开独立 Worktree 执行返修并级联更新文档/截图")
        return data


pipeline_coordinator = PipelineCoordinator()
