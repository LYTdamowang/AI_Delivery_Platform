# 里程碑 M4 阶段验收报告（知识资产直接导入中心 + 多项目并发与限流唤醒）

- **标签版本**：`v2.0-m4`
- **日期**：2026-12-26
- **总体状态**：通过（M0～M4 全量后端测试全绿，前端离线构建 `0` 错误，行数红线 `0` 违例）

---

## 1. 交付模块清单

| 模块 | 核心文件 | 职责与防坑覆盖 |
| :--- | :--- | :--- |
| `M4-T1` 安全模板直接导入中心 | `backend/app/services/template_manager.py`、`backend/app/api/projects.py` | 3 套内置种子模板；`.zip` 导入硬拦截 Zip Slip / Zip Bomb 并剥离 `.git`/`.env*`/`node_modules`/`.venv`（`P-20`）；支持本地目录、Git `--depth=1`、已完成项目一键沉淀转模板与新建项目应用模板脚手架。 |
| `M4-T2` 五层约束规则管理中心 | `backend/app/services/policy_manager.py`、`backend/app/api/assets.py` | 5 层默认规则种子；`.md/.txt/.docx/.pdf` 上传 `>3,000` 字按标题智能无损切片（`P-09`）；在线增删改启停与 `SHA-256` 自动重算。 |
| `M4-T3/T4` 并发调度、限流唤醒与崩溃对账 | `backend/app/services/resource_scheduler.py`、`backend/app/main.py` | 跨项目并发信号量与优先级/交期排序；`QUOTA_HIT` 保留 Worktree 且 `retry_count` 不增加，按 `wake_at` 定时自动唤醒（`P-18`）；启动崩溃对账恢复残留 `running` 任务并完整保留 `ActionInboxItem`（`P-19`）。 |
| 前端知识与资产中心 | `frontend/src/components/assets/{TemplateCenterPanel,PolicyEditorPanel}.tsx`、`AssetsCenterPage.tsx` | 网页端模板导入与五层规则切片/编辑工作台。 |

---

## 2. 验收测试结果

- **M0～M4 全量后端回归**：`pytest -v` 全部通过（含 `test_template_zip_blocks_slip_and_strips_secrets`、`test_long_policy_slices_without_tail_truncation_and_updates_sha`、`test_global_concurrency_queue_priority_ordering`、`test_quota_hit_preserves_worktree_and_wakes_on_timer`、`test_startup_reconciliation_recovers_tasks_and_keeps_inbox`）。
- **前端构建**：`npm.cmd run build` → `0` 错误。
- **行数红线扫描**：`0` 违例。
