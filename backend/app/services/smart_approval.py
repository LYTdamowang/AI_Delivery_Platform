"""智能分级命令审批引擎（SmartApprovalEngine，FR-05 / P-10 / AC-05-1）。

核心规则：
1. read-only 会话（如独立 QA Reviewer）触发任何写入/高危审批一律直接拒绝。
2. workspace-write 沙箱内：严格校验路径不越界且命令匹配开发/测试白名单（pytest/python/ruff/npm/mvn/go/git只读）
   → 毫秒级自动放行（accept）并记审计事件，绝不打断无人值守流水线。
3. 沙箱外写入、高危删除（rm -rf ../、del /s）、全局安装、外发推送等
   → 持久化写入 ActionInboxItem(item_type="approval") 并挂起 Future，用户在网页决议后同回合无缝继续。
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.models import ActionInboxItem
from app.services.event_bus import event_bus
from app.utils.redact import redact_data

_DANGEROUS_PATTERNS = (
    re.compile(r"(?i)\brm\s+-[a-z]*r[a-z]*f?\b.*\.\."),
    re.compile(r"(?i)\b(del|rmdir|rd)\s+/[sq]"),
    re.compile(r"(?i)\bremove-item\b.*-recurse"),
    re.compile(r"(?i)\bgit\s+push\b"),
    re.compile(r"(?i)\bgit\s+reset\s+--hard\b"),
    re.compile(r"(?i)\bnpm\s+install\s+-g\b"),
    re.compile(r"(?i)\bpip\s+install\s+--user\b"),
    re.compile(r"(?i)\bcurl\b|\bwget\b|\binvoke-webrequest\b"),
    re.compile(r"(?i)\bsudo\b|\bchmod\s+777\b"),
    re.compile(r"\.\.[/\\]"),
)
_SAFE_CMD_PREFIXES = (
    "pytest",
    "python",
    "ruff",
    "mypy",
    "npm test",
    "npm run",
    "npx vitest",
    "mvn test",
    "mvn compile",
    "mvn package",
    "go test",
    "go vet",
    "go build",
    "git status",
    "git diff",
    "git log",
)


def _extract_command_text(params: dict[str, Any]) -> str:
    raw = params.get("command") or params.get("cmd") or ""
    if isinstance(raw, list):
        return " ".join(str(x) for x in raw).strip()
    return str(raw).strip()


def _is_inside_worktree(target_raw: str | None, worktree_path: Path) -> bool:
    if not target_raw:
        return True
    try:
        wt = worktree_path.resolve()
        candidate = Path(target_raw)
        resolved = candidate.resolve() if candidate.is_absolute() else (wt / candidate).resolve()
        return resolved == wt or resolved.is_relative_to(wt)
    except (OSError, ValueError):
        return False


def classify_approval(
    method: str,
    params: dict[str, Any],
    *,
    worktree_path: str,
    sandbox_mode: str,
) -> tuple[bool, str]:
    """返回 (should_auto_accept, reason)。"""
    if sandbox_mode == "read-only":
        return False, "read-only 沙箱禁止审批写入或执行操作"

    wt = Path(worktree_path)
    cwd_raw = params.get("cwd") or params.get("workdir")
    if cwd_raw and not _is_inside_worktree(str(cwd_raw), wt):
        return False, f"请求工作目录越出沙箱: {cwd_raw}"

    if "fileChange" in method or "file_change" in method:
        changes = params.get("changes") or []
        if isinstance(changes, list) and changes:
            for ch in changes:
                if isinstance(ch, dict) and ch.get("path"):
                    if not _is_inside_worktree(str(ch["path"]), wt):
                        return False, f"文件修改目标越出沙箱: {ch['path']}"
            return True, "文件修改严格限定在当前 Worktree 沙箱内"
        return False, "未声明具体沙箱修改路径"

    cmd = _extract_command_text(params)
    if not cmd:
        return False, "命令内容为空"
    for pat in _DANGEROUS_PATTERNS:
        if pat.search(cmd):
            return False, f"命中高危操作规则: {cmd[:120]}"

    cmd_lower = cmd.lower().lstrip("./")
    if any(cmd_lower == p or cmd_lower.startswith(p + " ") or cmd_lower.startswith(p + "\t") for p in _SAFE_CMD_PREFIXES):
        return True, f"命中沙箱常规开发/测试白名单: {cmd[:80]}"

    return False, f"未在自动放行白名单内，需人工确认: {cmd[:120]}"


class SmartApprovalEngine:
    """持久化收件箱与内存 Future 联动的异步审批协调器。"""

    def __init__(self) -> None:
        self._waiters: dict[int, asyncio.Future[str]] = {}
        self._run_to_items: dict[int, set[int]] = {}

    async def evaluate_or_wait(
        self,
        *,
        project_id: int,
        task_id: int | None,
        run_id: int,
        worktree_path: str,
        sandbox_mode: str,
        method: str,
        params: dict[str, Any],
        timeout_seconds: float = 600.0,
    ) -> str:
        """评估审批请求：白名单毫秒自动放行，否则落库 ActionInboxItem 挂起等待人工决议。"""
        safe_params = redact_data(params)
        auto_ok, reason = classify_approval(
            method, safe_params, worktree_path=worktree_path, sandbox_mode=sandbox_mode
        )
        if auto_ok:
            event_bus.publish(
                "approval.auto_accepted",
                f"已自动放行沙箱常规操作：{method}",
                project_id=project_id,
                task_id=task_id,
                agent_run_id=run_id,
                actor="SmartApprovalEngine",
                why_reason=reason,
                next_action="Codex 无需停顿继续执行当前回合",
                details={"method": method, "command": _extract_command_text(safe_params)[:200]},
            )
            return "accept"

        if sandbox_mode == "read-only":
            return "decline"

        with db_manager.session() as db:
            item = ActionInboxItem(
                project_id=project_id,
                task_id=task_id,
                agent_run_id=run_id,
                item_type="approval",
                status="open",
                title=f"高风险操作待审批：{method}",
                payload={"method": method, "reason": reason, "params": safe_params},
            )
            db.add(item)
            db.commit()
            db.refresh(item)
            inbox_id = item.id

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self._waiters[inbox_id] = fut
        self._run_to_items.setdefault(run_id, set()).add(inbox_id)

        event_bus.publish(
            "approval.required",
            f"检测到高风险操作，已挂起等待人工审批：{reason}",
            project_id=project_id,
            task_id=task_id,
            agent_run_id=run_id,
            severity="warning",
            actor="SmartApprovalEngine",
            why_reason=reason,
            next_action="在全局 Action Inbox 批准或拒绝后，原回合无缝继续",
            details={"inbox_item_id": inbox_id, "method": method},
        )

        try:
            return await asyncio.wait_for(fut, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            self._resolve_db_timeout(inbox_id)
            return "decline"
        finally:
            self._waiters.pop(inbox_id, None)
            ids = self._run_to_items.get(run_id)
            if ids is not None:
                ids.discard(inbox_id)

    def _resolve_db_timeout(self, inbox_id: int) -> None:
        with db_manager.session() as db:
            row = db.get(ActionInboxItem, inbox_id)
            if row is not None and row.status == "open":
                row.status = "resolved"
                row.resolution = {"decision": "decline", "reason": "approval_timeout"}
                row.resolved_at = datetime.now(UTC)
                db.commit()

    def resolve(self, inbox_item_id: int, decision: str) -> bool:
        """唤醒挂起的审批 Future；返回是否存在活跃内存等待者。"""
        mapped = "accept" if decision in ("accept", "acceptForSession") else "decline"
        fut = self._waiters.pop(inbox_item_id, None)
        if fut is not None and not fut.done():
            fut.set_result(mapped)
            return True
        return False

    def cancel_for_run(self, run_id: int) -> int:
        """任务取消或进程退出时自动拒绝关联挂起审批，避免死锁。"""
        ids = list(self._run_to_items.pop(run_id, set()))
        for item_id in ids:
            fut = self._waiters.pop(item_id, None)
            if fut is not None and not fut.done():
                fut.set_result("decline")
        return len(ids)


smart_approval_engine = SmartApprovalEngine()
