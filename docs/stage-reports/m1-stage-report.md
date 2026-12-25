# 里程碑 M1 阶段验收报告（无损上下文引擎 + 10 工具 MCP + codex app-server 运行时）

- **标签版本**：`v2.0-m1`
- **日期**：2026-12-25
- **总体状态**：通过（后端 `22/22` 测试全绿，前端离线构建 `0` 错误，行数红线 `0` 违例）

---

## 1. 交付模块清单

| 模块 | 核心文件 | 职责与防坑覆盖 |
| :--- | :--- | :--- |
| `M1-T1` 多格式无损需求摄入 | `backend/app/services/document_ingestor.py` | 支持 `.md/.txt/.docx/.pdf/.xlsx`/图片离线无损转 `.extracted.md` 并提交基准分支；生成章节 `toc.json`；空白/纯图片扫描 PDF（`< 20` 字符）硬拦截返回 `422`（`P-08`）。 |
| `M1-T2` 内置 10 工具只读 MCP | `backend/app/mcp/{registry,server}.py` | 提供全部 10 个只读/结构化回传工具与角色/`read-only` 沙箱鉴权，严禁暴露状态推进或合并接口；支持 `FastMCP` 优先与零依赖 `StdioJsonRpcMcpServer` 自动回退（`P-08`/`P-09`）。 |
| `M1-T3` 零静默截断预算器 | `backend/app/services/context_engine.py` | 超预算自动切 `toc_mcp` 引导 MCP 分章读取；`> 20,000` 字自动规划批次并校验 100% 章节覆盖；规则按五层切片绝不截尾并记录 `SHA-256` 指纹（`P-08`/`P-09`）。 |
| `M1-T4` `CodexAppServerExecutor` 与智能审批 | `backend/app/executors/{base,codex_app_server}.py`、`backend/app/services/{smart_approval,codex_settings,run_logger}.py` | 按次运行受 `ProcessSupervisor` 托管（告别旧版全局死锁单例）；沙箱常规开发/测试命令毫秒自动放行、沙箱外高危命令持久化入 `Action Inbox` 并同回合唤醒（`P-10`）；支持 `thread/resume`（`P-14`）、`QUOTA_HIT` 分类（`P-18`）与实时额度读取。 |
| `M1-T5` API 与前端工作台 | `backend/app/api/{codex_settings,inbox,projects,runs}.py`、`frontend/src/components/{settings/CodexQuotaCard,inbox/ActionInboxPanel,terminal/M1ContextAndRunSandbox}.tsx` | 打通项目管理、文档上传与 TOC 浏览、Codex 额度看板、全局收件箱决议与单任务探针终端；完成零外网下载离线 React 18 + Vite 5 + TS 构建适配层（`src/lib/{query,router,icons}.tsx`）。 |

---

## 2. 验证结果

- **后端测试**：`pytest -v`（覆盖 M0 + M1 全量 22 个用例）→ **`22 passed in 42.96s`**
  - `test_long_docx_preserves_tail_sentinel_and_triggers_toc_mode`：32,000 字 `.docx` 末尾条款 `FR-99` 与表格 100% 保真留存，`truncated=False`，覆盖率校验精准。
  - `test_xlsx_extraction_and_blank_scanned_pdf_rejected`：`.xlsx` 转 GFM 表格成功；空白扫描 PDF 返回 `422`。
  - `test_all_10_mcp_tools_and_strict_role_isolation`：10 工具契约全绿，`developer` 与 `workspace-write` 调用 `submit_qa_verdict` 抛出 `PermissionError`。
  - `test_smart_approval_auto_accepts_safe_and_suspends_dangerous`：沙箱内 `pytest -q` 自动 `accept`，沙箱外 `rm -rf ../outside` 挂起落库 `ActionInboxItem` 并决议 `decline` 后同回合结束、目录零 `WinError 32`。
  - `test_thread_resume_and_quota_hit` & `test_real_host_codex_ping_if_authenticated`：真机 `codex app-server` 握手与额度读取通过。
- **前端构建**：`npm.cmd run build`（`tsc --noEmit && vite build`）→ 通过（`0` 错误）。
- **代码体积红线**：后端 `app/**/*.py` 全量 `≤ 400` 行，前端 `src/**/*.{ts,tsx}` 全量 `≤ 300` 行（`0` 违例）。

---

## 3. 遗留与下一阶段

- M2 将在 M1 基础上构建单脑 6 阶段 `PipelineCoordinator`、DAG 拓扑调度器、`MergeEngine`（`P-11`/`P-12`/`P-14`）及前端 SVG DAG 图与双栏 Git Diff 评审视图。
