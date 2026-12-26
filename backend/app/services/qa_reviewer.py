"""独立只读 QA 审查器与有界自愈熔断控制器（M3-T4 / P-15 / P-17）。

核心机制：
1. 防假测与空壳测试扫描：识别无断言测试或纯 `assert True` / `assert 1 == 1` 空壳测试；
2. 结合 `VerificationRunner` 真实退出码与只读审查结论产出 `qa_verdict`；
3. 错误栈指纹 `error_fingerprint` 去重有界自愈与熔断：连续 2 次相同指纹或累计重试达
   `max_retry_count=3` 时立即熔断，保留 Worktree 现场并推送 `circuit_breaker` 至 Action Inbox。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, AgentRun, Project, Task, VerificationRun
from app.services.event_bus import event_bus

_FAKE_ASSERT_RE = re.compile(r"^\s*assert\s+(True|1\s*==\s*1|['\"]ok['\"])\s*$", re.IGNORECASE | re.MULTILINE)
_REAL_ASSERT_RE = re.compile(r"\b(assert\b|assertEquals|assertTrue|assertFalse|assertThrows|pytest\.raises|expect\()", re.IGNORECASE)
_DEF_TEST_RE = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(", re.MULTILINE)


def scan_empty_or_fake_tests(repo_path: Path) -> list[dict[str, str]]:
    """静态扫描测试文件，拦截空壳测试与纯 `assert True` 伪断言（P-15）。"""
    defects: list[dict[str, str]] = []
    search_dirs = [repo_path / "tests", repo_path / "backend" / "tests", repo_path / "src" / "test"]
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for tfile in sorted(sdir.rglob("*")):
            if not tfile.is_file() or tfile.suffix not in (".py", ".java", ".ts", ".js"):
                continue
            text = tfile.read_text(encoding="utf-8", errors="replace")
            rel = tfile.relative_to(repo_path).as_posix()
            if _FAKE_ASSERT_RE.search(text):
                defects.append(
                    {
                        "severity": "high",
                        "file": rel,
                        "reason": "检测到纯 `assert True` / `assert 1 == 1` 空壳假断言（P-15）",
                        "fix_instruction": "替换为验证真实业务逻辑输出与边界条件的实质性断言",
                    }
                )
            if tfile.suffix == ".py" and _DEF_TEST_RE.search(text) and not _REAL_ASSERT_RE.search(text):
                defects.append(
                    {
                        "severity": "high",
                        "file": rel,
                        "reason": "检测到测试函数缺少任何有效断言",
                        "fix_instruction": "补充业务结果断言或异常校验断言",
                    }
                )
    return defects


def evaluate_qa_verdict(project_id: int, verification_id: int | None = None, *, task_id: int | None = None) -> dict[str, Any]:
    """独立只读审查：强制核对真实退出码 + 防假测扫描（杜绝 AI 伪造 test-report.md）。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        if verification_id is not None:
            vrun = db.get(VerificationRun, verification_id)
        else:
            vrun = (
                db.query(VerificationRun)
                .filter(VerificationRun.project_id == project_id)
                .order_by(VerificationRun.id.desc())
                .first()
            )
        if vrun is None:
            return {"passed": False, "defects": [{"severity": "high", "file": "", "reason": "缺少平台独立 VerificationRunner 验证证据"}]}
        v_status = vrun.status
        v_id = vrun.id
        cmds = list(vrun.commands_executed or [])

    defects = scan_empty_or_fake_tests(repo_path)
    if v_status == "failed":
        failed_steps = [c for c in cmds if c.get("status") == "failed"]
        defects.insert(
            0,
            {
                "severity": "critical",
                "file": failed_steps[0].get("component", "") if failed_steps else "",
                "reason": f"平台实跑构建/测试退出码非 0（忽略任何自宣通过报告，P-15）",
                "fix_instruction": (failed_steps[0].get("stderr_tail") or failed_steps[0].get("stdout_tail") or "请修复测试失败")[:300],
            },
        )

    passed = len(defects) == 0 and v_status in ("passed", "degraded")
    verdict = {
        "passed": passed,
        "verification_status": v_status,
        "sandbox_mode": "read-only",
        "defects": defects,
    }
    with db_manager.session() as db:
        row = db.get(VerificationRun, v_id)
        if row is not None:
            row.qa_verdict = verdict
            if not passed and row.status == "passed":
                row.status = "failed"
            db.commit()

    event_bus.publish(
        "qa.passed" if passed else "qa.failed",
        f"只读 QA 审查{'通过' if passed else f'拦截（{len(defects)} 项缺陷）'}",
        project_id=project_id,
        task_id=task_id,
        severity="info" if passed else "warning",
        actor="ReviewerAgent(read-only)",
        why_reason="综合独立退出码与空壳假测静态审计",
        next_action="允许阶段自动封板" if passed else "进入有界自愈循环或触发熔断",
        details={"verification_id": v_id, "defect_count": len(defects)},
    )
    return verdict


def record_failure_and_check_breaker(
    task_id: int,
    error_fingerprint: str,
    error_message: str,
    *,
    max_retry_count: int = 3,
) -> dict[str, Any]:
    """记录失败指纹并判定是否触发熔断（连续 2 次相同指纹 或 累计 >= max_retry_count，P-17）。"""
    with db_manager.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise LookupError(f"任务不存在: {task_id}")
        prev_run = (
            db.query(AgentRun)
            .filter(AgentRun.task_id == task_id, AgentRun.error_fingerprint.isnot(None))
            .order_by(AgentRun.id.desc())
            .first()
        )
        repeated = prev_run is not None and prev_run.error_fingerprint == error_fingerprint
        run = AgentRun(
            project_id=task.project_id,
            task_id=task_id,
            executor_kind="verifier",
            agent_role="fixer",
            sandbox_mode="workspace-write",
            status="failed",
            error_fingerprint=error_fingerprint,
            error_message=error_message[:1000],
        )
        db.add(run)
        db.flush()
        task.retry_count += 1
        should_trip = repeated or task.retry_count >= max_retry_count
        pid = task.project_id
        task_key = task.task_key
        retries = task.retry_count
        reason = (
            f"连续两次命中相同错误栈指纹 ({error_fingerprint[:10]})"
            if repeated
            else f"累计自动修复已达上限 ({retries}/{max_retry_count})"
        )
        inbox_id: int | None = None
        if should_trip:
            task.status = "failed"
            item = ActionInboxItem(
                project_id=pid,
                task_id=task_id,
                agent_run_id=run.id,
                item_type="circuit_breaker",
                status="open",
                title=f"自愈熔断待人工介入：{task_key}",
                payload={
                    "reason": reason,
                    "error_fingerprint": error_fingerprint,
                    "retry_count": retries,
                    "error_message": error_message[:500],
                },
            )
            db.add(item)
            db.flush()
            inbox_id = item.id
        else:
            task.status = "ready"
        db.commit()

    if should_trip:
        event_bus.publish(
            "circuit_breaker.tripped",
            f"任务 {task_key} 已触发自愈熔断（P-17），保留 Worktree 现场等待介入",
            project_id=pid,
            task_id=task_id,
            severity="error",
            actor="QaCircuitBreaker",
            why_reason=reason,
            next_action="在全局 Action Inbox 注入提示后恢复重试",
            details={"error_fingerprint": error_fingerprint, "inbox_item_id": inbox_id},
        )
    return {
        "tripped": should_trip,
        "repeated_fingerprint": repeated,
        "retry_count": retries,
        "error_fingerprint": error_fingerprint,
        "inbox_item_id": inbox_id,
        "reason": reason if should_trip else "",
    }
