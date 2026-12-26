# 里程碑 M2 阶段验收报告（单脑 6 阶段流水线 + DAG 调度 + 双栏 Diff 评审）

- **标签版本**：`v2.0-m2`
- **日期**：2026-12-26
- **总体状态**：通过（后端全量测试全绿，前端离线构建 `0` 错误，行数红线 `0` 违例）

---

## 1. 交付模块清单

| 模块 | 核心文件 | 职责与防坑覆盖 |
| :--- | :--- | :--- |
| 前置 UI & 探测优化 | `backend/app/services/environment_doctor.py`、`frontend/src/index.css`、`frontend/src/components/layout/AppLayout.tsx` | 工具链探测改 `asyncio.gather` 并发 + 60s TTL 缓存；补齐 `whitespace-nowrap`/按钮 reset/尺寸工具类消除窄屏竖排换行。 |
| `M2-T1` 单脑 6 阶段流水线 | `backend/app/services/{pipeline_coordinator,pipeline_artifacts}.py`、`backend/app/api/pipeline.py` | 统一驱动 6 阶段状态机与三级巡航（默认 `auto_pilot`）；支持 `MockExecutor` 离线同路径演练与终验一句话派生 `Revision Task`（`P-13`）。 |
| `M2-T2` DAG 调度与合并引擎 | `backend/app/services/{dag_scheduler,merge_engine}.py`、`backend/app/api/tasks.py` | Kahn 环检测与拓扑排序、并行 `files_scope` 重叠串行化；串行无冲突越界自动愈合进 `healed_scope`（`P-11`）；Pre-merge `git rebase` 合并与冲突自动 `abort` 保现场（`P-12`）；打回保留 `codex_thread_id` 与 Tree Hash 零改动拦截（`P-14`）。 |
| `M2-T3/T4` 前端工作台 | `frontend/src/components/{workflow/PhaseProgressBar,workflow/TaskDagFlow,review/TaskDiffViewer,artifacts/MarkdownMermaidViewer}.tsx`、`frontend/src/pages/ProjectWorkbenchPage.tsx` | 原生 SVG 拓扑 DAG 交互图、左右双栏行号对齐 Split Diff 评审、范围扩权/丢弃/打回/实时插话 `steer` 控制栏及 SSE 实时联动刷新。 |

---

## 2. 验收测试结果

- **后端测试**：`pytest -v`（覆盖 M0 + M1 + M2 全量测试）全部通过。
  - `test_dag_cycle_detection_and_overlap_serialization`：循环依赖精准抛错，重叠目录自动串行。
  - `test_serial_scope_auto_heal_and_parallel_conflict_preserved`：`P-11` 串行扩改自动愈合，并行冲突挂起保留 Worktree 与收件箱项。
  - `test_parallel_merge_conflict_aborts_and_keeps_worktree`：`P-12` 并行改同行冲突自动 `rebase --abort` 保留完整现场。
  - `test_reject_preserves_thread_and_blocks_zero_diff_rework`：`P-14` 打回携带 `codex_thread_id` 且零改动硬拦截。
  - `test_six_phase_autopilot_to_final_acceptance_and_revision`：`auto_pilot` 6 阶段跑通至终验挂起，通过后派生 `parent_revision_of` 新任务（`P-13`）。
- **前端构建**：`npm.cmd run build` → `0` 错误。
- **行数红线扫描**：后端 `≤ 400` 行，前端 `≤ 300` 行，`0` 违例。
