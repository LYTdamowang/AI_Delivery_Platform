# Milestone M0 阶段验收报告 — 物理隔离地基与防坑内核

- **阶段标签**：`v2.0-m0`
- **日期**：2026-12-25
- **平台源码仓库**：`D:/AI_Delivery_Platform`（仅含 `backend/`、`frontend/`、`docs/`，零客户数据/运行日志污染）
- **运行数据根目录（`DATA_ROOT`）**：跨平台零配置默认（Windows `D:/AI_Delivery_Data`，macOS/Linux `~/.ai-delivery-platform`）

---

## 1. M0 交付清单

| 任务编号 | 模块 | 关键文件 | 状态 |
| :--- | :--- | :--- | :---: |
| `M0-T1` | 11 表 ORM 模型与 Alembic 初始迁移 | `backend/app/models/*.py`, `backend/migrations/versions/0001_initial_v2_schema.py`, `backend/app/core/database.py` | ✅ |
| `M0-T2` | `StorageManager` 物理隔离护栏与存储设置页 | `backend/app/core/storage.py`, `backend/app/api/system.py`, `frontend/src/components/settings/StorageSettingsCard.tsx` | ✅ |
| `M0-T3` | 零轮询 `EventBus` 与 SSE `Last-Event-ID` 实时流 | `backend/app/services/event_bus.py`, `backend/app/api/stream.py`, `frontend/src/hooks/useEventStream.ts` | ✅ |
| `M0-T4` | 跨平台 `ProcessSupervisor`（64 位 Job Object / Process Group）、`.cmd` 解析、动态端口池与 `EnvironmentDoctor` | `backend/app/services/process_supervisor.py`, `backend/app/services/environment_doctor.py`, `frontend/src/components/settings/EnvironmentDoctorCard.tsx` | ✅ |
| `M0-T5` | 外置 `WorktreeGuard` 归属硬校验、`quarantine/` 隔离备份、LF 与大小写重名预检 | `backend/app/services/worktree_guard.py` | ✅ |
| 前端切片 | React 19 + TS + Vite + Tailwind v4 + TanStack Query v5 + React Router v7 工作台骨架 | `frontend/src/App.tsx`, `frontend/src/components/layout/AppLayout.tsx`, `frontend/src/pages/*.tsx` | ✅ |

---

## 2. 防坑契约回归验证（故障注入测试 `15 passed`）

| 防坑编号 | 测试用例 | 验证结果 |
| :--- | :--- | :---: |
| `P-01` | `test_customer_runs_and_tmp_dirs_are_preserved` | ✅ `src/runs/scheduler.py` 与 `src/tmp/worker.py` 100% 保留并正常入库合并 |
| `P-02` | `test_corrupted_shell_worktree_raises_and_quarantines` | ✅ 删除 `.git` 触发 `WorktreeCorruptedError` 并备份至 `quarantine/`，零穿透平台仓库 |
| `P-03` | `test_kill_process_tree_reaps_grandchild_and_releases_dir_handle` | ✅ 64 位 Win32 Job Object < 1s 清零持有文件句柄的孙进程，`shutil.rmtree` 零 `WinError 32` |
| `P-04` | `test_resolve_and_run_cmd_wrapper_without_shell_injection` | ✅ 含空格路径的 `npm.CMD` 与中文参数 `.cmd` 脚本在 `shell=False` 下安全执行 |
| `P-05` | `test_dynamic_port_pool_bounds_and_uniqueness` | ✅ 动态端口池严格在 `20000..29999` 分配唯一空闲端口，避开 `3000/5173/8000/8080/18900/18901` |
| `P-06` | `test_storage_rejects_nesting_inside_platform_repo_and_parent` / `test_storage_blocks_hot_switch_when_task_or_process_running` | ✅ 嵌套/父目录返回 `422`；存在 `running` 任务返回 `409`；正常切换持久化 `bootstrap.json` 并迁移新库 |
| `P-07` | `test_gitattributes_lf_and_case_collision_and_tree_hash` | ✅ `.gitattributes` 强制 `eol=lf`，Tree Hash 与大小写重名检查通过 |
| `P-12` | `test_parallel_rebase_conflict_aborts_and_preserves_worktree` | ✅ 并行 Rebase 冲突自动 `abort` 保留完整工作现场 |
| `P-19` | `test_sse_stream_exits_quickly_on_shutdown_sentinel` | ✅ `Last-Event-ID` 增量补齐零重复，停机哨兵 `< 0.5s` 退出活跃 SSE 流 |

---

## 3. 代码规模与构建门禁审计

- **后端 Python 单文件上限（≤ 400 行）**：全部通过（最高 `process_supervisor.py` 373 行、`worktree_guard.py` 368 行）。
- **前端 TS/TSX 单文件上限（≤ 300 行）**：全部通过（最高 `StorageSettingsCard.tsx` 188 行）。
- **后端全量测试**：`15 passed, 1 warning in 15.84s`（仅余 Starlette `TestClient` 对 `httpx` 的弃用提示）。
- **前端生产构建（`tsc -b && vite build`）**：待下方 `npm.cmd run build` 确认结果后即提交并打标 `v2.0-m0`。

---

## 4. 本轮实测修复记录

1. `process_supervisor.py::build_safe_argv`：移除手拼 `cmd.exe /d /s /c` 包装（含空格路径 `C:\Program Files\nodejs\npm.cmd` 会被 `cmd` 截断），改为直接交由 `subprocess.Popen([resolved, *argv[1:]], shell=False)`。
2. `worktree_guard.py::init_project_repo`：为 `src/` 与 `tests/` 添加 `.gitkeep`，确保 Git Worktree 检出时目录骨架完整。
3. `tests/conftest.py::api_client`：先写入隔离 `bootstrap.json` 再移除 `AI_DELIVERY_DATA_ROOT`，杜绝测试期间 `lifespan` 触碰宿主机默认 `D:/AI_Delivery_Data`。
4. `alembic.ini` & `pyproject.toml`：补充 `path_separator = os` 与 `asyncio_default_fixture_loop_scope = "function"`，消除配置弃用告警。
