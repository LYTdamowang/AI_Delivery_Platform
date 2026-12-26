"""可选原生 Git 远端同步器（RemoteGitSync，M5-T3 / P-20）。

安全红线：
1. 纯原生 `git remote` + `git push`，零 `gh` CLI 强依赖；
2. 仓库分离硬校验：规范化比对目标 URL 与平台自身仓库 `PLATFORM_REPO_ROOT` 远端 URL，
   若相同直接抛 `PlatformRepoCollisionError`（HTTP 422）严禁混推；
3. 推送前强制跑敏感密钥阻断扫描（`scan_repo_secrets`）；
4. `force=True` 必须经 `ActionInboxItem` 二次审批后方可强推。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from app.core.config import PLATFORM_REPO_ROOT
from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import ActionInboxItem, Project
from app.services.event_bus import event_bus
from app.services.export_packager import SecretLeakBlockedError, scan_repo_secrets
from app.services.merge_engine import extract_commit_split_diff

_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


def _safe_git_read(repo_path: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(
        [str(repo_path.parent.resolve()), str(storage_manager.data_root.resolve()), str(PLATFORM_REPO_ROOT.parent.resolve())]
    )
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=15, shell=False,
    )


class PlatformRepoCollisionError(ValueError):
    """目标远端与平台自身源码仓库冲突（P-20）。"""


class ForcePushApprovalRequiredError(RuntimeError):
    """force push 需先在 Action Inbox 完成人工二次审批。"""

    def __init__(self, inbox_item_id: int) -> None:
        super().__init__(f"force push 已挂起等待人工审批（待办 #{inbox_item_id}）")
        self.inbox_item_id = inbox_item_id


def _normalize_git_url(url: str) -> str:
    s = (url or "").strip().lower().rstrip("/")
    if s.endswith(".git"):
        s = s[:-4]
    s = re.sub(r"^git@([^:]+):", r"https://\1/", s)
    return s


def _get_platform_remotes() -> set[str]:
    remotes: set[str] = {_normalize_git_url("https://github.com/LYTdamowang/AI_Delivery_Platform.git")}
    cp = subprocess.run(
        ["git", "-C", str(PLATFORM_REPO_ROOT), "remote", "-v"],
        capture_output=True, text=True, timeout=10, shell=False,
    )
    if cp.returncode == 0:
        for ln in cp.stdout.splitlines():
            parts = ln.split()
            if len(parts) >= 2:
                remotes.add(_normalize_git_url(parts[1]))
    return remotes


def bind_remote_git(project_id: int, remote_url: str) -> dict[str, Any]:
    """绑定项目私有远端仓库 URL（严禁绑定平台自身仓库）。"""
    clean_url = remote_url.strip()
    if not clean_url:
        raise ValueError("远端仓库 URL 不能为空")
    norm = _normalize_git_url(clean_url)
    if norm in _get_platform_remotes() or "ai_delivery_platform" in norm:
        raise PlatformRepoCollisionError("禁止将客户项目绑定至平台自身仓库（AI_Delivery_Platform），请使用独立远端仓库（P-20）")

    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        proj.remote_git_url = clean_url
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        db.commit()

    # 配置本地客户仓库 origin
    existing = subprocess.run(["git", "-C", str(repo_path), "remote", "get-url", "origin"], capture_output=True, timeout=10)
    if existing.returncode == 0:
        subprocess.run(["git", "-C", str(repo_path), "remote", "set-url", "origin", clean_url], capture_output=True, timeout=10)
    else:
        subprocess.run(["git", "-C", str(repo_path), "remote", "add", "origin", clean_url], capture_output=True, timeout=10)

    return {"project_id": project_id, "remote_git_url": clean_url}


def push_remote_git(project_id: int, *, branch: str = "main", force: bool = False) -> dict[str, Any]:
    """执行密钥扫描并原生 `git push` 至已绑定远端（force 需审批）。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        if not proj.remote_git_url:
            raise ValueError("尚未绑定远端仓库 URL")
        remote_url = proj.remote_git_url
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()

    if _normalize_git_url(remote_url) in _get_platform_remotes():
        raise PlatformRepoCollisionError("检测到远端指向平台自身仓库，已硬阻断推送")

    findings = scan_repo_secrets(repo_path)
    if findings:
        raise SecretLeakBlockedError(findings)

    if force:
        with db_manager.session() as db:
            approved = (
                db.query(ActionInboxItem)
                .filter(
                    ActionInboxItem.project_id == project_id,
                    ActionInboxItem.item_type == "approval",
                    ActionInboxItem.status == "resolved",
                    ActionInboxItem.title.like("%force push%"),
                )
                .order_by(ActionInboxItem.id.desc())
                .first()
            )
            is_approved = approved is not None and (approved.resolution or {}).get("decision") in ("accept", "approve")
            if not is_approved:
                item = ActionInboxItem(
                    project_id=project_id,
                    item_type="approval",
                    status="open",
                    title=f"高危操作待审批：force push 至 {branch}",
                    payload={"remote_git_url": remote_url, "branch": branch, "force": True},
                )
                db.add(item)
                db.commit()
                db.refresh(item)
                raise ForcePushApprovalRequiredError(item.id)

    args = ["git", "-C", str(repo_path), "push"]
    if force:
        args.append("--force")
    args.extend(["origin", branch])
    cp = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, shell=False)
    if cp.returncode != 0:
        raise RuntimeError(f"git push 失败: {cp.stderr.strip() or cp.stdout.strip()}")

    event_bus.publish(
        "git.pushed",
        f"已安全推送分支 {branch} 至远端仓库",
        project_id=project_id,
        actor="RemoteGitSync",
        why_reason="通过仓库分离校验与敏感密钥阻断扫描",
        next_action="可在远端仓库核对最新提交",
        details={"remote_git_url": remote_url, "branch": branch, "force": force},
    )
    return {"pushed": True, "remote_git_url": remote_url, "branch": branch, "force": force}


def get_local_git_overview(project_id: int, *, limit: int = 20) -> dict[str, Any]:
    """只读读取项目本地 Git 仓库摘要、封板标签与最近提交时间线（零写操作）。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_rel = proj.repo_rel_path
        remote_url = proj.remote_git_url
    repo_path = (storage_manager.data_root / repo_rel).resolve()
    branch = _safe_git_read(repo_path, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip() or "main"
    head_sha = _safe_git_read(repo_path, ["rev-parse", "HEAD"]).stdout.strip()
    cnt_raw = _safe_git_read(repo_path, ["rev-list", "--count", "HEAD"]).stdout.strip()
    total_commits = int(cnt_raw) if cnt_raw.isdigit() else 0
    is_clean = not _safe_git_read(repo_path, ["status", "--porcelain"]).stdout.strip()

    tags_raw = _safe_git_read(
        repo_path,
        ["for-each-ref", "--sort=-creatordate", "--format=%(refname:short)\t%(objectname:short)\t%(creatordate:iso-strict)\t%(contents:subject)", "refs/tags"],
    ).stdout
    tags: list[dict[str, str]] = []
    for ln in tags_raw.splitlines():
        parts = ln.split("\t", 3)
        if len(parts) >= 4 and parts[0].strip():
            tags.append({"name": parts[0].strip(), "sha": parts[1].strip(), "created_at": parts[2].strip(), "subject": parts[3].strip()})

    log_raw = _safe_git_read(
        repo_path,
        ["log", f"-n{max(1, min(limit, 50))}", "--pretty=format:%H%x1f%h%x1f%an%x1f%aI%x1f%s"],
    ).stdout
    commits: list[dict[str, str]] = []
    for ln in log_raw.splitlines():
        parts = ln.split("\x1f")
        if len(parts) >= 5 and parts[0].strip():
            commits.append({"sha": parts[0].strip(), "short_sha": parts[1].strip(), "author": parts[2].strip(), "committed_at": parts[3].strip(), "subject": parts[4].strip()})

    return {
        "project_id": project_id,
        "repo_abs_path": str(repo_path),
        "repo_rel_path": repo_rel,
        "branch": branch,
        "head_sha": head_sha,
        "total_commits": total_commits,
        "is_clean": is_clean,
        "remote_git_url": remote_url,
        "tags": tags,
        "commits": commits,
    }


def get_local_commit_diff(project_id: int, sha: str) -> dict[str, Any]:
    """只读读取指定本地提交的双栏 Diff（严格校验 SHA 防参数注入）。"""
    clean_sha = (sha or "").strip()
    if not _SHA_RE.match(clean_sha):
        raise ValueError(f"非法 commit SHA 格式: {clean_sha}")
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
    verify = _safe_git_read(repo_path, ["cat-file", "-t", clean_sha])
    if verify.returncode != 0 or verify.stdout.strip() != "commit":
        raise LookupError(f"提交不存在: {clean_sha}")
    subject = _safe_git_read(repo_path, ["show", "-s", "--pretty=format:%s", clean_sha]).stdout.strip()
    files = extract_commit_split_diff(repo_path, clean_sha)
    return {"project_id": project_id, "sha": clean_sha, "subject": subject, "files": files}
