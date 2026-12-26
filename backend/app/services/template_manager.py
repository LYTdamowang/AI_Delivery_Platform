"""项目模板资产管理与安全直接导入中心（M4-T1 / P-20）。

安全红线：
1. `.zip` 导入逐条目校验 `resolve().is_relative_to(staging_dir)` 严防 Zip Slip (`../`) 穿越；
2. 限制解压总大小 <= 200MB、总文件数 <= 5,000 严防 Zip Bomb；
3. 自动剥离 `.git/`、`node_modules/`、`.venv/`、`__pycache__/` 与 `.env`（保留 `.env.example`）；
4. 支持内置种子、Zip 上传、本地目录、Git URL `--depth=1` 导入及已完成项目一键反哺转模板。
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager, to_posix_rel
from app.models import Project, Template

_MAX_ZIP_BYTES = 200 * 1024 * 1024
_MAX_ZIP_FILES = 5_000
_STRIP_DIR_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "target"}

_BUILTIN_TEMPLATES = (
    {
        "slug": "fullstack-fastapi-react",
        "name": "FastAPI + React/TS 全栈基准模板",
        "project_kind": "web_fullstack",
        "showcase_profile": "web_app",
        "tags": ["python", "fastapi", "react", "typescript", "web"],
        "tech_stack": ["Python 3.12", "FastAPI", "React", "TypeScript", "Vite"],
        "files": {
            "README.md": "# FastAPI + React/TS 全栈模板\n\n双组件标准脚手架，含独立 `.delivery/toolchain.yaml`。\n",
            ".delivery/toolchain.yaml": (
                "version: 1\nproject_kind: web_fullstack\nshowcase_profile: web_app\ncomponents:\n"
                "  - id: backend\n    work_dir: backend\n    language: python\n    framework: fastapi\n"
                "    required_tools: [python]\n    build_cmd: python -m compileall -q src\n    test_cmd: pytest -q\n"
            ),
            "backend/src/main.py": "def health():\n    return {'status': 'ok'}\n",
            "backend/tests/test_health.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\nfrom main import health\n\ndef test_health():\n    assert health()['status'] == 'ok'\n",
        },
    },
    {
        "slug": "backend-java-maven",
        "name": "Java 17 + Maven 3.9 API 服务模板",
        "project_kind": "backend_api",
        "showcase_profile": "backend_api",
        "tags": ["java", "maven", "api", "junit"],
        "tech_stack": ["Java 17", "Maven 3.9", "JUnit 5"],
        "files": {
            "README.md": "# Java Maven API 基准模板\n\n支持离线 `mvn -B -o test` 高速验证与 OpenAPI 沙箱展厅。\n",
            ".delivery/toolchain.yaml": (
                "version: 1\nproject_kind: backend_api\nshowcase_profile: backend_api\ncomponents:\n"
                "  - id: java-api\n    work_dir: .\n    language: java\n    framework: maven\n"
                "    required_tools: [java, mvn]\n    build_cmd: mvn -B -o -DskipTests compile\n    test_cmd: mvn -B -o test\n"
            ),
        },
    },
    {
        "slug": "python-cli-agent",
        "name": "Python CLI / AI Agent 基准模板",
        "project_kind": "cli_tool",
        "showcase_profile": "cli_or_agent",
        "tags": ["python", "cli", "agent"],
        "tech_stack": ["Python 3.12", "pytest"],
        "files": {
            "README.md": "# Python CLI / Agent 模板\n\n自带终端轨迹回放展品规范与单元测试骨架。\n",
            "src/cli.py": "def run_cli(name: str) -> str:\n    return f'hello {name.strip()}'\n",
            "tests/test_cli.py": "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\nfrom cli import run_cli\n\ndef test_cli():\n    assert run_cli(' world ') == 'hello world'\n",
        },
    },
)


class TemplateSecurityError(ValueError):
    """模板 Zip 路径穿越、超限炸弹或非法路径（P-20）。"""


def _safe_slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", name).strip("-").lower()
    return s[:48] or "template"


def _should_strip(rel_parts: tuple[str, ...]) -> bool:
    if any(p in _STRIP_DIR_NAMES for p in rel_parts):
        return True
    fname = rel_parts[-1].lower() if rel_parts else ""
    if fname == ".env" or (fname.startswith(".env.") and fname != ".env.example"):
        return True
    return False


def _serialize_template(t: Template) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "source_kind": t.source_kind,
        "project_kind": t.project_kind,
        "showcase_profile": t.showcase_profile,
        "tags": list(t.tags or []),
        "tech_stack": list(t.tech_stack or []),
        "storage_rel_path": t.storage_rel_path,
        "usage_count": t.usage_count,
        "success_rate": t.success_rate,
        "is_active": t.is_active,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def seed_builtin_templates() -> int:
    """幂等初始化内置标准种子模板。"""
    created = 0
    base_dir = storage_manager.data_root / "assets" / "templates"
    base_dir.mkdir(parents=True, exist_ok=True)
    with db_manager.session() as db:
        for spec in _BUILTIN_TEMPLATES:
            existing = db.query(Template).filter(Template.name == spec["name"]).first()
            if existing is not None:
                continue
            target_dir = (base_dir / spec["slug"]).resolve()
            target_dir.mkdir(parents=True, exist_ok=True)
            for rel, content in spec["files"].items():
                p = target_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            db.add(
                Template(
                    name=spec["name"],
                    source_kind="builtin",
                    project_kind=spec["project_kind"],
                    showcase_profile=spec["showcase_profile"],
                    tags=spec["tags"],
                    tech_stack=spec["tech_stack"],
                    storage_rel_path=to_posix_rel(target_dir, storage_manager.data_root),
                    manifest_json={"files": sorted(spec["files"].keys())},
                    is_active=True,
                )
            )
            created += 1
        if created:
            db.commit()
    return created


def list_templates(project_kind: str | None = None, tags: list[str] | None = None) -> list[dict[str, Any]]:
    wanted_tags = {t.lower() for t in (tags or []) if t.strip()}
    with db_manager.session() as db:
        rows = db.query(Template).filter(Template.is_active.is_(True)).order_by(Template.id.asc()).all()
        items = []
        for t in rows:
            score = 0
            if project_kind and t.project_kind == project_kind:
                score += 5
            t_tags = {str(x).lower() for x in (t.tags or [])}
            score += len(t_tags & wanted_tags) * 2
            d = _serialize_template(t)
            d["match_score"] = score
            items.append(d)
    items.sort(key=lambda x: (-x["match_score"], -x["usage_count"], x["id"]))
    return items


def import_template_zip(
    name: str,
    zip_bytes: bytes,
    *,
    project_kind: str = "web_fullstack",
    showcase_profile: str = "web_app",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """安全解压并导入 `.zip` 模板（硬拦截 Zip Slip / Zip Bomb 并剥离 .git/.env，P-20）。"""
    slug = _safe_slug(name)
    dest_root = (storage_manager.data_root / "assets" / "templates" / f"zip_{slug}").resolve()
    staging = Path(tempfile.mkdtemp(prefix="tpl_zip_")).resolve()
    stripped: list[str] = []
    kept: list[str] = []
    total_size = 0

    try:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise TemplateSecurityError("无效的 ZIP 压缩包") from exc

        with zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_FILES:
                raise TemplateSecurityError(f"ZIP 文件数量超出上限 ({len(infos)} > {_MAX_ZIP_FILES})")
            for info in infos:
                raw_name = info.filename.replace("\\", "/")
                if raw_name.startswith("/") or re.match(r"^[a-zA-Z]:", raw_name):
                    raise TemplateSecurityError(f"检测到非法绝对路径条目: {raw_name}")
                parts = tuple(p for p in raw_name.split("/") if p)
                if ".." in parts:
                    raise TemplateSecurityError(f"检测到 Zip Slip 路径穿越条目: {raw_name}")
                if info.is_dir() or not parts:
                    continue
                if _should_strip(parts):
                    stripped.append("/".join(parts))
                    continue
                total_size += info.file_size
                if total_size > _MAX_ZIP_BYTES:
                    raise TemplateSecurityError("ZIP 解压总大小超过 200MB 安全上限（防炸弹）")
                target = (staging / Path(*parts)).resolve()
                if not target.is_relative_to(staging):
                    raise TemplateSecurityError(f"解压目标逃逸沙箱目录: {raw_name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                kept.append("/".join(parts))

        if dest_root.exists():
            shutil.rmtree(dest_root)
        dest_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging, dest_root)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    with db_manager.session() as db:
        tpl = Template(
            name=name.strip(),
            source_kind="zip_upload",
            project_kind=project_kind,
            showcase_profile=showcase_profile,
            tags=tags or [],
            tech_stack=[],
            storage_rel_path=to_posix_rel(dest_root, storage_manager.data_root),
            manifest_json={"files_count": len(kept), "stripped": stripped[:50]},
            is_active=True,
        )
        db.add(tpl)
        db.commit()
        db.refresh(tpl)
        data = _serialize_template(tpl)
    data["stripped_entries"] = stripped
    return data


def _copy_clean_tree(src: Path, dst: Path) -> tuple[list[str], list[str]]:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    kept: list[str] = []
    stripped: list[str] = []
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        parts = rel.parts
        if _should_strip(parts):
            stripped.append(rel.as_posix())
            continue
        if item.is_file():
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            kept.append(rel.as_posix())
    return kept, stripped


def import_template_local(name: str, local_dir: str, *, project_kind: str = "web_fullstack", showcase_profile: str = "web_app", tags: list[str] | None = None) -> dict[str, Any]:
    src = Path(local_dir).resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"本地模板目录不存在: {local_dir}")
    dest = (storage_manager.data_root / "assets" / "templates" / f"local_{_safe_slug(name)}").resolve()
    kept, stripped = _copy_clean_tree(src, dest)
    with db_manager.session() as db:
        tpl = Template(
            name=name.strip(),
            source_kind="local_dir",
            project_kind=project_kind,
            showcase_profile=showcase_profile,
            tags=tags or [],
            storage_rel_path=to_posix_rel(dest, storage_manager.data_root),
            manifest_json={"files_count": len(kept), "stripped": stripped[:50]},
        )
        db.add(tpl)
        db.commit()
        db.refresh(tpl)
        return {**_serialize_template(tpl), "stripped_entries": stripped}


def import_template_git(name: str, git_url: str, *, project_kind: str = "web_fullstack", showcase_profile: str = "web_app", tags: list[str] | None = None) -> dict[str, Any]:
    staging = Path(tempfile.mkdtemp(prefix="tpl_git_")).resolve()
    try:
        cp = subprocess.run(["git", "clone", "--depth=1", git_url, str(staging / "repo")], capture_output=True, text=True, timeout=60, shell=False)
        if cp.returncode != 0:
            raise RuntimeError(f"浅克隆失败: {cp.stderr.strip() or cp.stdout.strip()}")
        dest = (storage_manager.data_root / "assets" / "templates" / f"git_{_safe_slug(name)}").resolve()
        kept, stripped = _copy_clean_tree(staging / "repo", dest)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    with db_manager.session() as db:
        tpl = Template(
            name=name.strip(),
            source_kind="git_url",
            project_kind=project_kind,
            showcase_profile=showcase_profile,
            tags=tags or [],
            storage_rel_path=to_posix_rel(dest, storage_manager.data_root),
            manifest_json={"files_count": len(kept), "stripped": stripped[:50], "git_url": git_url},
        )
        db.add(tpl)
        db.commit()
        db.refresh(tpl)
        return {**_serialize_template(tpl), "stripped_entries": stripped}


def promote_project_to_template(project_id: int, name: str | None = None) -> dict[str, Any]:
    """将已完成项目一键反哺沉淀为复用模板。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo = (storage_manager.data_root / proj.repo_rel_path).resolve()
        tpl_name = (name or f"{proj.name} 沉淀模板").strip()
        dest = (storage_manager.data_root / "assets" / "templates" / f"promoted_{proj.id}_{_safe_slug(tpl_name)}").resolve()
        kept, stripped = _copy_clean_tree(repo, dest)
        tpl = Template(
            name=tpl_name,
            source_kind="project_promoted",
            project_kind="web_fullstack",
            showcase_profile=proj.showcase_profile,
            tags=["promoted", proj.showcase_profile],
            storage_rel_path=to_posix_rel(dest, storage_manager.data_root),
            manifest_json={"promoted_from_project_id": proj.id, "files_count": len(kept), "stripped": stripped[:50]},
        )
        db.add(tpl)
        db.commit()
        db.refresh(tpl)
        return {**_serialize_template(tpl), "stripped_entries": stripped}


def apply_template_to_repo(template_id: int, repo_path: Path) -> None:
    """新建项目时将模板脚手架铺入隔离仓库并提交基线。"""
    with db_manager.session() as db:
        tpl = db.get(Template, template_id)
        if tpl is None:
            return
        src = (storage_manager.data_root / tpl.storage_rel_path).resolve()
        tpl.usage_count += 1
        db.commit()
    if not src.is_dir():
        return
    for item in src.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(src)
        if _should_strip(rel.parts):
            continue
        target = repo_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
    subprocess.run(["git", "-C", str(repo_path), "add", "-A"], capture_output=True, timeout=30)
    subprocess.run(
        ["git", "-C", str(repo_path), "-c", "user.name=AI Delivery Platform", "-c", "user.email=platform@ai-delivery.local", "commit", "-q", "-m", f"chore: apply template #{template_id}"],
        capture_output=True,
        timeout=30,
    )
