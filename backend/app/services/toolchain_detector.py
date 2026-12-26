"""多技术栈工具链探测与跨平台降级器（ToolchainDetector，M3-T1 / P-04 / P-07）。

职责：
1. 解析客户仓库 `.delivery/toolchain.yaml`（缺失时按目录特征自动推断 Python/Node/Java/Go/iOS 组件）；
2. 将组件信息同步写入 `project_components` 表；
3. 联动 `EnvironmentDoctor`：缺失必要工具（如 Windows 下 Go / xcodebuild）时标记
   `degraded_static_only` 并产出明确指引，避免死循环报错；
4. 跨平台命令适配：Windows 下将 `.venv/bin/` 映射为 `.venv/Scripts/`。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Project, ProjectComponent
from app.services.environment_doctor import probe_host_environment


def adapt_command_for_os(cmd: str) -> str:
    """跨平台命令适配：Windows 下转换 .venv/bin/ 为 .venv/Scripts/（P-07）。"""
    if not cmd:
        return cmd
    if os.name == "nt":
        return cmd.replace(".venv/bin/", ".venv\\Scripts\\").replace("./.venv/bin/", ".venv\\Scripts\\")
    return cmd


def parse_toolchain_yaml(repo_path: Path) -> list[dict[str, Any]]:
    """读取 `.delivery/toolchain.yaml`，若缺失则按常见特征文件自动推断组件。"""
    yaml_path = repo_path / ".delivery" / "toolchain.yaml"
    if yaml_path.is_file():
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        comps = data.get("components") or []
        if isinstance(comps, list) and comps:
            return [c for c in comps if isinstance(c, dict) and c.get("id")]

    inferred: list[dict[str, Any]] = []
    # 单仓或多组件自动推断
    if (repo_path / "pom.xml").is_file():
        inferred.append(
            {
                "id": "java-api",
                "work_dir": ".",
                "language": "java",
                "framework": "maven",
                "required_tools": ["java", "mvn"],
                "build_cmd": "mvn -B -o -DskipTests compile",
                "test_cmd": "mvn -B -o test",
                "lint_cmd": "",
            }
        )
    if (repo_path / "go.mod").is_file():
        inferred.append(
            {
                "id": "go-service",
                "work_dir": ".",
                "language": "go",
                "framework": "go-mod",
                "required_tools": ["go"],
                "build_cmd": "go build ./...",
                "test_cmd": "go test ./...",
                "lint_cmd": "go vet ./...",
            }
        )
    if any(repo_path.glob("*.xcodeproj")) or (repo_path / "Package.swift").is_file():
        inferred.append(
            {
                "id": "ios-app",
                "work_dir": ".",
                "language": "swift",
                "framework": "ios",
                "required_tools": ["xcodebuild"],
                "build_cmd": "xcodebuild -version",
                "test_cmd": "",
                "lint_cmd": "",
            }
        )
    if (repo_path / "package.json").is_file():
        inferred.append(
            {
                "id": "frontend",
                "work_dir": ".",
                "language": "typescript",
                "framework": "node",
                "required_tools": ["node", "npm"],
                "build_cmd": "npm run build",
                "test_cmd": "",
                "lint_cmd": "",
            }
        )
    elif (repo_path / "frontend" / "package.json").is_file():
        inferred.append(
            {
                "id": "frontend",
                "work_dir": "frontend",
                "language": "typescript",
                "framework": "react-vite",
                "required_tools": ["node", "npm"],
                "build_cmd": "npm run build",
                "test_cmd": "",
                "lint_cmd": "",
            }
        )
    if (repo_path / "backend" / "requirements.txt").is_file() or (repo_path / "backend" / "pyproject.toml").is_file():
        inferred.append(
            {
                "id": "backend",
                "work_dir": "backend",
                "language": "python",
                "framework": "fastapi",
                "required_tools": ["python"],
                "build_cmd": "python -m compileall -q .",
                "test_cmd": "pytest -q",
                "lint_cmd": "",
            }
        )
    elif not inferred and (
        (repo_path / "requirements.txt").is_file()
        or (repo_path / "pyproject.toml").is_file()
        or any((repo_path / "tests").glob("test_*.py"))
        or any((repo_path / "src").glob("*.py"))
    ):
        inferred.append(
            {
                "id": "app",
                "work_dir": ".",
                "language": "python",
                "framework": "python",
                "required_tools": ["python"],
                "build_cmd": "python -m compileall -q src",
                "test_cmd": "pytest -q",
                "lint_cmd": "",
            }
        )
    return inferred


async def sync_project_components(project_id: int) -> list[dict[str, Any]]:
    """探测项目组件并对照宿主机工具链写入 project_components（含缺失降级状态）。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()

    raw_comps = parse_toolchain_yaml(repo_path)
    env_report = await probe_host_environment()
    tool_map = {t["tool"]: t for t in env_report["tools"]}

    results: list[dict[str, Any]] = []
    with db_manager.session() as db:
        for spec in raw_comps:
            comp_key = str(spec["id"])
            req_tools = [str(x).lower() for x in (spec.get("required_tools") or [])]
            missing = [t for t in req_tools if not tool_map.get(t, {}).get("available")]
            guidance = [
                tool_map.get(t, {}).get("guidance") or f"宿主机缺失工具 {t}，已降级为静态检查模式。"
                for t in missing
            ]
            env_status = "degraded_static_only" if missing else "ready"
            norm_spec = {
                **spec,
                "missing_tools": missing,
                "degraded_guidance": guidance,
            }
            existing = (
                db.query(ProjectComponent)
                .filter(
                    ProjectComponent.project_id == project_id,
                    ProjectComponent.component_key == comp_key,
                )
                .first()
            )
            if existing is None:
                existing = ProjectComponent(
                    project_id=project_id,
                    component_key=comp_key,
                    work_dir=str(spec.get("work_dir") or "."),
                    language=str(spec.get("language") or "unknown"),
                    framework=str(spec.get("framework") or ""),
                    env_status=env_status,
                    toolchain_spec=norm_spec,
                )
                db.add(existing)
            else:
                existing.work_dir = str(spec.get("work_dir") or ".")
                existing.language = str(spec.get("language") or "unknown")
                existing.framework = str(spec.get("framework") or "")
                existing.env_status = env_status
                existing.toolchain_spec = norm_spec
            db.flush()
            results.append(
                {
                    "id": existing.id,
                    "component_key": comp_key,
                    "work_dir": existing.work_dir,
                    "language": existing.language,
                    "framework": existing.framework,
                    "env_status": env_status,
                    "missing_tools": missing,
                    "degraded_guidance": guidance,
                    "toolchain_spec": norm_spec,
                }
            )
        db.commit()
    return results
