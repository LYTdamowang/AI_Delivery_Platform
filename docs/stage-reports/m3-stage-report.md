# 里程碑 M3 阶段验收报告（多技术栈工具链 + 双层无人质检与阶段自动封板）

- **标签版本**：`v2.0-m3`
- **日期**：2026-12-26
- **总体状态**：通过（后端测试全绿，前端离线构建 `0` 错误，行数红线 `0` 违例）

---

## 1. 交付模块清单

| 模块 | 核心文件 | 职责与防坑覆盖 |
| :--- | :--- | :--- |
| `M3-T1` 工具链探测与降级 | `backend/app/services/toolchain_detector.py` | 解析 `.delivery/toolchain.yaml` 或自动推断组件，Windows 下 `.venv/bin/` 转 `.venv/Scripts/`，缺失工具（如 `Go`/`xcodebuild`）标记 `degraded_static_only`（`P-04`/`P-07`）。 |
| `M3-T2` 独立 `VerificationRunner` | `backend/app/services/verification_runner.py` | 脱离 AI 实跑构建/测试/Lint，解析 JUnit XML，签发带 `SHA-256` 的防伪 `verification-evidence.json`（`P-15`）。 |
| `M3-T3` 防白屏校验与导图 | `backend/app/services/visual_verifier.py` | `Pillow` PNG 像素标准差防白屏门禁 + Playwright/离线 HTML 回退截图 + Mermaid 离线高清 `.svg` 导出（`P-05`/`P-16`）。 |
| `M3-T4` 只读 QA 与指纹熔断 | `backend/app/services/qa_reviewer.py` | 空壳/纯 `assert True` 假测扫描、`read-only` 审查、`error_fingerprint` 重复指纹/上限熔断推入 Action Inbox（`P-15`/`P-17`）。 |
| `M3-T5` 阶段自动封板与级联 | `backend/app/services/stage_sealer.py`、`backend/app/api/artifacts.py`、`ArtifactExplorerPanel.tsx` | 任务开发志 `Txx-*.md`、文档非空无 `TODO` 校验、`stage-report-0x.md`、`stage/0x-*` Git Tag、`v1→v2` 血缘与返修反向级联同步（`P-13`）；防路径穿越 `403`。 |

---

## 2. 验收测试结果

- **M3 新增测试全部通过**：
  - `test_fake_test_report_blocked_then_passes_after_fix`：伪造 `test-report.md` 无法绕过门禁；修复后退出码 `0` 签发 `evidence_sha256`（`P-15`）。
  - `test_go_and_ios_missing_toolchain_degrade_gracefully`：`Go`/`iOS` 在 Windows 准确降级 `degraded_static_only`。
  - `test_artifact_content_blocks_path_traversal`：`../../secret.txt` 严格返回 HTTP `403`。
  - `test_blank_screenshot_rejected_and_rendered_html_passes`：纯白 PNG 拦截，正常渲染通过（`P-16`）。
  - `test_circuit_breaker_trips_on_repeated_fingerprint`：连续相同指纹精准熔断入收件箱（`P-17`）。
  - `test_stage_seal_git_tag_and_revision_cascade_v2`：产出 `.svg` 图表、`stage/02-architecture-v1` Tag，返修级联更新 `v1 → v2`（`P-13`）。
- **前端构建**：`npm.cmd run build` → `0` 错误。
- **行数红线扫描**：`0` 违例。
