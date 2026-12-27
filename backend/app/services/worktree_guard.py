"""外置 Git Worktree 沙箱护栏（WorktreeGuard，FR-06 / P-01 / P-02 / P-07 / P-12）。

核心防坑设计：
1. P-01：彻底废除启发式目录名忽略/删文件黑名单，仅以客户仓库 .gitignore 与 git status 为准；
   客户代码中的 src/runs/、src/tmp/ 等目录 100% 安全。
2. P-02：全部 Git 命令注入跨平台 GIT_CEILING_DIRECTORIES（os.pathsep），
   操作前硬校验 `.git` 存在且 `git rev-parse --git-common-dir` 精确指向目标客户主仓库；
   损坏现场自动移入 DATA_ROOT/runtime/quarantine/ 备份并抛 WorktreeCorruptedError，绝不静默通过。
3. P-07：初始化强制写入 .gitattributes (eol=lf) 并提供大小写重名文件预检。
4. P-12：合并前自动在 Worktree 内执行 `git rebase <target>`，冲突自动 abort 并保留现场。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import PLATFORM_REPO_ROOT
from app.core.storage import storage_manager

_DEFAULT_GITATTRIBUTES = """* text=auto eol=lf
*.cmd text eol=crlf
*.bat text eol=crlf
*.png binary
*.jpg binary
*.jpeg binary
*.webp binary
*.ico binary
*.pdf binary
*.docx binary
*.xlsx binary
*.zip binary
"""

# 严禁包含 runs/ 或 *.tmp，防止误伤客户项目业务目录（P-01）
_DEFAULT_GITIGNORE = """# Python
__pycache__/
*.py[cod]
*$py.class
.pytest_cache/
.mypy_cache/
.ruff_cache/
.venv/
venv/

# Node / Java / Build
node_modules/
dist/
target/

# OS
.DS_Store
Thumbs.db
"""

_GIT_IDENTITY = (
    "-c", "user.name=AI Delivery Platform",
    "-c", "user.email=platform@ai-delivery.local",
)


class WorktreeError(RuntimeError):
    """Git Worktree 通用异常。"""


class WorktreeCorruptedError(WorktreeError):
    """Worktree .git 缺失或归属异常，现场已隔离备份（P-02）。"""

    def __init__(self, message: str, quarantine_path: Path | None = None) -> None:
        super().__init__(message)
        self.quarantine_path = quarantine_path


class WorktreeMergeConflictError(WorktreeError):
    """Pre-merge Rebase 或合并冲突，已自动 abort 并保留工作现场（P-12）。"""


def _clear_readonly(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        pass
    func(path)


def _git_env(*ceiling_dirs: Path) -> dict[str, str]:
    env = os.environ.copy()
    raw_dirs: list[str] = []
    for d in (*ceiling_dirs, storage_manager.data_root, PLATFORM_REPO_ROOT.parent):
        try:
            s = str(d.resolve())
        except OSError:
            continue
        if s not in raw_dirs:
            raw_dirs.append(s)
    env["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(raw_dirs)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _run_git(
    cwd: Path,
    args: list[str],
    *,
    ceiling_dirs: tuple[Path, ...] = (),
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_git_env(*ceiling_dirs),
            timeout=timeout,
            shell=False,
        )
    except FileNotFoundError as exc:
        raise WorktreeError("系统未安装 git 或不在 PATH 中") from exc
    except subprocess.TimeoutExpired as exc:
        raise WorktreeError(f"git 命令超时: {' '.join(args[:2])}") from exc


def _quarantine_dir(target: Path, label: str) -> Path:
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = storage_manager.quarantine_dir / f"{label}_{ts}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(target), str(dest))
    return dest


class WorktreeGuard:
    """管理受管客户项目主仓库与外置任务 Worktree 沙箱。"""

    def init_project_repo(self, project_id: int, slug: str) -> Path:
        """初始化纯净客户项目 Git 仓库（main 分支 + LF 换行约束 + 无 runs/ 黑名单）。"""
        repo_path = (storage_manager.repos_dir / f"proj_{project_id}_{slug}").resolve()
        if (repo_path / ".git").exists():
            return repo_path
        repo_path.mkdir(parents=True, exist_ok=True)
        (repo_path / ".gitattributes").write_text(_DEFAULT_GITATTRIBUTES, encoding="utf-8")
        (repo_path / ".gitignore").write_text(_DEFAULT_GITIGNORE, encoding="utf-8")
        (repo_path / "src").mkdir(exist_ok=True)
        (repo_path / "tests").mkdir(exist_ok=True)
        (repo_path / "src" / ".gitkeep").write_text("", encoding="utf-8")
        (repo_path / "tests" / ".gitkeep").write_text("", encoding="utf-8")

        cp = _run_git(repo_path, ["init", "-b", "main"], ceiling_dirs=(repo_path.parent,))
        if cp.returncode != 0:
            raise WorktreeError(f"初始化项目仓库失败: {cp.stderr.strip() or cp.stdout.strip()}")
        _run_git(repo_path, ["add", "-A"], ceiling_dirs=(repo_path.parent,))
        commit_cp = _run_git(
            repo_path,
            [*_GIT_IDENTITY, "commit", "-q", "-m", "chore: initialize project repository"],
            ceiling_dirs=(repo_path.parent,),
        )
        if commit_cp.returncode != 0:
            raise WorktreeError(f"创建初始提交失败: {commit_cp.stderr.strip() or commit_cp.stdout.strip()}")
        return repo_path

    def worktree_path(self, project_id: int, task_id: int) -> Path:
        """返回标准外置 Worktree 绝对路径。"""
        return (storage_manager.worktrees_dir / f"proj_{project_id}" / f"task_{task_id}").resolve()

    def verify_worktree(self, worktree_path: Path, repo_path: Path, *, quarantine: bool = True) -> None:
        """硬校验 Worktree `.git` 存在且归属目标客户主仓库（P-02）。"""
        wt = worktree_path.resolve()
        repo = repo_path.resolve()
        expected_common_dir = (repo / ".git").resolve()

        def _fail(reason: str) -> None:
            q_path: Path | None = None
            if quarantine and wt.exists():
                q_path = _quarantine_dir(wt, wt.name)
            raise WorktreeCorruptedError(reason, quarantine_path=q_path)

        if not wt.is_dir():
            raise WorktreeCorruptedError(f"Worktree 目录不存在: {wt}")
        if not (wt / ".git").exists():
            _fail(f"Worktree 缺失 .git 标识（空壳目录）: {wt}")

        cp = _run_git(wt, ["rev-parse", "--git-common-dir"], ceiling_dirs=(wt.parent,))
        if cp.returncode != 0:
            _fail(f"Worktree .git 元数据损坏: {cp.stderr.strip() or cp.stdout.strip()}")

        raw_common = cp.stdout.strip()
        actual_common = Path(raw_common)
        if not actual_common.is_absolute():
            actual_common = (wt / actual_common).resolve()
        else:
            actual_common = actual_common.resolve()

        if actual_common != expected_common_dir:
            _fail(
                f"Worktree 归属不匹配: 实际指向 {actual_common}，期望 {expected_common_dir}"
            )

    def create_worktree(
        self,
        project_id: int,
        task_id: int,
        repo_path: Path,
        *,
        base_ref: str = "main",
    ) -> tuple[Path, str]:
        """幂等创建独立任务 Worktree；若残留目录损坏则先隔离备份再重建。"""
        wt = self.worktree_path(project_id, task_id)
        repo = repo_path.resolve()
        branch = f"task/{task_id}"

        if wt.exists():
            try:
                self.verify_worktree(wt, repo, quarantine=True)
                return wt, branch
            except WorktreeCorruptedError:
                _run_git(repo, ["worktree", "prune"], ceiling_dirs=(repo.parent,))
            if wt.exists():
                shutil.rmtree(wt, ignore_errors=True)

        wt.parent.mkdir(parents=True, exist_ok=True)
        cp = _run_git(
            repo,
            ["worktree", "add", "-B", branch, str(wt), base_ref],
            ceiling_dirs=(repo.parent, wt.parent),
        )
        if cp.returncode != 0:
            raise WorktreeError(f"创建 Worktree 失败: {cp.stderr.strip() or cp.stdout.strip()}")
        self.verify_worktree(wt, repo, quarantine=False)
        return wt, branch

    def list_changed_files(self, worktree_path: Path, repo_path: Path) -> list[str]:
        """列出变更文件（先硬校验归属；不忽略任何自定义业务目录名，P-01/P-02）。"""
        self.verify_worktree(worktree_path, repo_path, quarantine=True)
        cp = _run_git(
            worktree_path,
            ["status", "--porcelain", "--untracked-files=all"],
            ceiling_dirs=(worktree_path.resolve().parent,),
        )
        if cp.returncode != 0:
            raise WorktreeError(f"git status 失败: {cp.stderr.strip() or cp.stdout.strip()}")
        files: list[str] = []
        for line in cp.stdout.splitlines():
            if len(line) < 4:
                continue
            name = line[3:].strip()
            if " -> " in name:
                name = name.split(" -> ")[-1].strip()
            if name.startswith('"') and name.endswith('"'):
                name = name[1:-1]
            files.append(name.replace("\\", "/"))
        return files

    def check_case_collisions(self, worktree_path: Path, repo_path: Path) -> list[tuple[str, str]]:
        """扫描工作区是否存在大小写重名路径碰撞（P-07）。"""
        self.verify_worktree(worktree_path, repo_path, quarantine=True)
        cp = _run_git(
            worktree_path,
            ["ls-files", "-co", "--exclude-standard"],
            ceiling_dirs=(worktree_path.resolve().parent,),
        )
        if cp.returncode != 0:
            raise WorktreeError(f"git ls-files 失败: {cp.stderr.strip() or cp.stdout.strip()}")
        seen: dict[str, str] = {}
        collisions: list[tuple[str, str]] = []
        for raw in cp.stdout.splitlines():
            rel = raw.strip().replace("\\", "/")
            if not rel:
                continue
            key = rel.lower()
            if key in seen and seen[key] != rel:
                collisions.append((seen[key], rel))
            else:
                seen[key] = rel
        return collisions

    def compute_tree_hash(self, worktree_path: Path, repo_path: Path) -> str:
        """计算工作区变更状态与文件内容的确定性 SHA-256 指纹（供 P-14 实质改动校验）。"""
        self.verify_worktree(worktree_path, repo_path, quarantine=True)
        changed = sorted(self.list_changed_files(worktree_path, repo_path))
        digest = hashlib.sha256()
        head_cp = _run_git(
            worktree_path,
            ["rev-parse", "HEAD"],
            ceiling_dirs=(worktree_path.resolve().parent,),
        )
        digest.update(head_cp.stdout.strip().encode("utf-8"))
        for rel in changed:
            digest.update(b"\0" + rel.encode("utf-8") + b"\0")
            full = (worktree_path / rel).resolve()
            if full.is_file() and full.is_relative_to(worktree_path.resolve()):
                digest.update(hashlib.sha256(full.read_bytes()).digest())
            else:
                digest.update(b"<DELETED>")
        return digest.hexdigest()

    def rebase_and_merge(
        self,
        worktree_path: Path,
        repo_path: Path,
        branch_name: str,
        commit_message: str,
        *,
        target_branch: str = "main",
    ) -> str:
        """提交 → Rebase 到最新目标分支 → 合并回主仓库，冲突自动 abort 保现场（P-12）。"""
        wt = worktree_path.resolve()
        repo = repo_path.resolve()
        self.verify_worktree(wt, repo, quarantine=True)

        collisions = self.check_case_collisions(wt, repo)
        if collisions:
            raise WorktreeError(f"检测到跨平台大小写重名文件冲突: {collisions}")

        changed = self.list_changed_files(wt, repo)
        if changed:
            add_cp = _run_git(wt, ["add", "-A"], ceiling_dirs=(wt.parent,))
            if add_cp.returncode != 0:
                raise WorktreeError(f"git add 失败: {add_cp.stderr.strip() or add_cp.stdout.strip()}")
            commit_cp = _run_git(
                wt,
                [*_GIT_IDENTITY, "commit", "-q", "-m", commit_message],
                ceiling_dirs=(wt.parent,),
            )
            if commit_cp.returncode != 0:
                raise WorktreeError(f"git commit 失败: {commit_cp.stderr.strip() or commit_cp.stdout.strip()}")

        rebase_cp = _run_git(
            wt,
            [*_GIT_IDENTITY, "rebase", target_branch],
            ceiling_dirs=(wt.parent,),
        )
        if rebase_cp.returncode != 0:
            err = rebase_cp.stderr.strip() or rebase_cp.stdout.strip()
            _run_git(wt, ["rebase", "--abort"], ceiling_dirs=(wt.parent,))
            raise WorktreeMergeConflictError(f"Rebase {target_branch} 冲突（已自动 abort 保留现场）: {err}")

        wt_head = _run_git(wt, ["rev-parse", "HEAD"], ceiling_dirs=(wt.parent,)).stdout.strip()
        target_head = _run_git(repo, ["rev-parse", target_branch], ceiling_dirs=(repo.parent,)).stdout.strip()
        if wt_head and target_head and wt_head == target_head:
            return ""

        merge_cp = _run_git(
            repo,
            [*_GIT_IDENTITY, "merge", "--no-ff", branch_name, "-m", f"merge({branch_name}): {commit_message}"],
            ceiling_dirs=(repo.parent,),
        )
        if merge_cp.returncode != 0:
            err = merge_cp.stderr.strip() or merge_cp.stdout.strip()
            _run_git(repo, ["merge", "--abort"], ceiling_dirs=(repo.parent,))
            raise WorktreeMergeConflictError(f"合并分支 {branch_name} 冲突（已自动回滚）: {err}")

        sha_cp = _run_git(repo, ["rev-parse", "HEAD"], ceiling_dirs=(repo.parent,))
        return sha_cp.stdout.strip()

    def remove_worktree(
        self,
        worktree_path: Path,
        repo_path: Path,
        *,
        branch_name: str | None = None,
        delete_branch: bool = True,
    ) -> None:
        """清理 Worktree 与可选分支（调用前请确保进程树已被 ProcessSupervisor 收割）。"""
        wt = worktree_path.resolve()
        repo = repo_path.resolve()
        if wt.exists():
            cp = _run_git(repo, ["worktree", "remove", "--force", str(wt)], ceiling_dirs=(repo.parent,))
            if cp.returncode != 0 and wt.exists():
                last_exc: Exception | None = None
                for attempt in range(5):
                    try:
                        shutil.rmtree(wt, onerror=_clear_readonly)
                        last_exc = None
                        break
                    except PermissionError as exc:
                        last_exc = exc
                        time.sleep(0.15 * (attempt + 1))
                if last_exc is not None and wt.exists():
                    raise WorktreeError(f"移除 Worktree 受阻（文件仍被占用）: {wt}") from last_exc
            if wt.exists():
                raise WorktreeError(f"移除 Worktree 失败: {wt}")
        _run_git(repo, ["worktree", "prune"], ceiling_dirs=(repo.parent,))
        if delete_branch and branch_name:
            _run_git(repo, ["branch", "-D", branch_name], ceiling_dirs=(repo.parent,))


worktree_guard = WorktreeGuard()
