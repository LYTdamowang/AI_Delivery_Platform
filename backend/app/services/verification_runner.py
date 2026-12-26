"""独立确定性程序验证器（VerificationRunner，M3-T2 / P-04 / P-15）。

铁律：
- 彻底脱离 AI 自述，严禁信任任何 `test-report.md` 文字宣称（P-15）；
- 通过 `ProcessSupervisor` 实跑真实 build_cmd / test_cmd / lint_cmd，解析 JUnit XML；
- 将退出码、命令轨迹与 JUnit 统计写入 `artifacts/reports/verification-evidence.json`
  并签发 `evidence_sha256` 存入 `verification_runs` 表。
"""

from __future__ import annotations

import hashlib
import json
import shlex
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Project, VerificationRun
from app.services.event_bus import event_bus
from app.services.process_supervisor import ExecutableNotFoundError, process_supervisor
from app.services.toolchain_detector import adapt_command_for_os, sync_project_components
from app.utils.redact import redact_text

EVIDENCE_REL_PATH = "artifacts/reports/verification-evidence.json"


def parse_junit_xml_dir(search_dir: Path) -> dict[str, Any]:
    """扫描并解析目录下全部 JUnit XML 测试报告。"""
    total = failures = errors = skipped = 0
    failed_cases: list[dict[str, str]] = []
    if not search_dir.exists():
        return {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "failed_cases": []}

    for xml_file in sorted(search_dir.rglob("*.xml")):
        if "surefire-reports" not in str(xml_file) and "junit" not in xml_file.name.lower() and "TEST-" not in xml_file.name:
            continue
        try:
            root = ET.parse(xml_file).getroot()
        except ET.ParseError:
            continue
        suites = [root] if root.tag == "testsuite" else list(root.findall(".//testsuite"))
        for suite in suites:
            total += int(suite.attrib.get("tests") or 0)
            failures += int(suite.attrib.get("failures") or 0)
            errors += int(suite.attrib.get("errors") or 0)
            skipped += int(suite.attrib.get("skipped") or 0)
            for tc in suite.findall("testcase"):
                fail_node = tc.find("failure")
                err_node = tc.find("error")
                node = fail_node if fail_node is not None else err_node
                if node is not None:
                    failed_cases.append(
                        {
                            "name": f"{tc.attrib.get('classname', '')}.{tc.attrib.get('name', '')}".strip("."),
                            "message": (node.attrib.get("message") or (node.text or "")[:300]).strip(),
                        }
                    )
    return {
        "tests": total,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "failed_cases": failed_cases[:30],
    }


def compute_error_fingerprint(text: str) -> str:
    """对失败输出提取标准化错误指纹（去除行号/内存地址噪声，供 P-17 熔断去重）。"""
    import re

    cleaned = re.sub(r"0x[0-9a-fA-F]+", "0xADDR", text or "")
    cleaned = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", "TS", cleaned)
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    tail = "\n".join(lines[-8:])
    return hashlib.sha256(tail.encode("utf-8")).hexdigest()[:24]


def _split_argv(cmd: str) -> list[str]:
    adapted = adapt_command_for_os(cmd)
    parts = shlex.split(adapted, posix=False)
    # 若是裸 `python` 或 `pytest` 且当前 venv 可用，确保命中一致的解释器
    cleaned = [p.strip('"') for p in parts]
    if cleaned and cleaned[0].lower() == "python":
        cleaned[0] = sys.executable
    elif cleaned and cleaned[0].lower() == "pytest":
        cleaned = [sys.executable, "-m", "pytest", *cleaned[1:]]
    return cleaned


async def run_project_verification(
    project_id: int,
    *,
    task_id: int | None = None,
    stage_scope: str = "verification",
    timeout_per_cmd: float = 120.0,
) -> dict[str, Any]:
    """实跑项目所有组件的构建/测试/Lint 并签发防伪证据 JSON。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()

    components = await sync_project_components(project_id)
    commands_log: list[dict[str, Any]] = []
    overall_status = "passed"
    has_degraded = False
    has_failure = False

    if not components:
        overall_status = "degraded"
        has_degraded = True

    for comp in components:
        comp_key = comp["component_key"]
        if comp["env_status"] != "ready":
            has_degraded = True
            commands_log.append(
                {
                    "component": comp_key,
                    "step": "env_check",
                    "cmd": "",
                    "exit_code": 0,
                    "status": "degraded_static_only",
                    "guidance": comp["degraded_guidance"],
                }
            )
            continue

        work_dir = (repo_path / comp["work_dir"]).resolve()
        if not work_dir.is_dir():
            work_dir = repo_path
        spec = comp["toolchain_spec"]
        for step in ("build_cmd", "test_cmd", "lint_cmd"):
            raw_cmd = str(spec.get(step) or "").strip()
            if not raw_cmd:
                continue
            argv = _split_argv(raw_cmd)
            try:
                res = await process_supervisor.run_command(argv, cwd=work_dir, timeout=timeout_per_cmd)
                rc = res.returncode
                out_tail = redact_text((res.stdout or "")[-2000:])
                err_tail = redact_text((res.stderr or "")[-2000:])
            except ExecutableNotFoundError as exc:
                has_degraded = True
                commands_log.append(
                    {
                        "component": comp_key,
                        "step": step,
                        "cmd": raw_cmd,
                        "exit_code": -1,
                        "status": "degraded_static_only",
                        "stderr_tail": str(exc),
                    }
                )
                continue

            entry = {
                "component": comp_key,
                "step": step,
                "cmd": raw_cmd,
                "exit_code": rc,
                "timed_out": res.timed_out,
                "status": "passed" if (rc == 0 and not res.timed_out) else "failed",
                "stdout_tail": out_tail,
                "stderr_tail": err_tail,
            }
            if rc != 0 or res.timed_out:
                has_failure = True
                entry["error_fingerprint"] = compute_error_fingerprint(err_tail or out_tail)
            commands_log.append(entry)

    if has_failure:
        overall_status = "failed"
    elif has_degraded:
        overall_status = "degraded"

    junit_summary = parse_junit_xml_dir(repo_path)
    if junit_summary["failures"] > 0 or junit_summary["errors"] > 0:
        overall_status = "failed"

    evidence_payload = {
        "project_id": project_id,
        "task_id": task_id,
        "stage_scope": stage_scope,
        "status": overall_status,
        "verified_at": datetime.now(UTC).isoformat(),
        "commands_executed": commands_log,
        "junit_summary": junit_summary,
    }
    raw_bytes = json.dumps(evidence_payload, ensure_ascii=False, indent=2).encode("utf-8")
    evidence_sha = hashlib.sha256(raw_bytes).hexdigest()

    evidence_file = repo_path / EVIDENCE_REL_PATH
    evidence_file.parent.mkdir(parents=True, exist_ok=True)
    evidence_file.write_bytes(raw_bytes)

    with db_manager.session() as db:
        vrun = VerificationRun(
            project_id=project_id,
            task_id=task_id,
            component_key=components[0]["component_key"] if len(components) == 1 else "all",
            stage_scope=stage_scope,
            status=overall_status,
            commands_executed=commands_log,
            junit_summary=junit_summary,
            screenshot_checks=[],
            qa_verdict={},
            evidence_rel_path=EVIDENCE_REL_PATH,
            evidence_sha256=evidence_sha,
            finished_at=datetime.now(UTC),
        )
        db.add(vrun)
        db.commit()
        db.refresh(vrun)
        vid = vrun.id

    event_bus.publish(
        f"verification.{overall_status}",
        f"独立程序验证完成：{overall_status}（签发 SHA256: {evidence_sha[:12]}）",
        project_id=project_id,
        task_id=task_id,
        severity="info" if overall_status == "passed" else "warning",
        actor="VerificationRunner",
        why_reason="脱离 AI 自述实跑构建/测试/Lint 真实退出码判定（P-15）",
        next_action="进入只读 QA 审查" if overall_status != "failed" else "派发修复任务直至真实退出码 0",
        details={"verification_id": vid, "evidence_sha256": evidence_sha},
    )
    return {
        "verification_id": vid,
        "status": overall_status,
        "evidence_rel_path": EVIDENCE_REL_PATH,
        "evidence_sha256": evidence_sha,
        "commands_executed": commands_log,
        "junit_summary": junit_summary,
    }
