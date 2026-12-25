# REST API、SSE 实时流与内置本地 MCP 完整接口契约

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿
- **后端基础地址**：`http://127.0.0.1:18900/api/v1`

---

## 1. REST API 完整端点规范

### 1.1 系统与存储配置（`DATA_ROOT` 安全管理）

| 方法 | 路径 | 说明 | 关键校验 / 响应 |
| :--- | :--- | :--- | :--- |
| `GET` | `/system/storage` | 读取当前 `DATA_ROOT`、来源（`env`/`bootstrap`/`default`）、磁盘占用与子目录清单 | 返回 `locked_by_running_tasks` 状态 |
| `PUT` | `/system/storage` | 网页端可视化切换 `DATA_ROOT`（持久化至 `bootstrap.json`，可选迁移旧数据） | 禁嵌平台仓库（`422`）；任务运行中禁切（`409`） |
| `GET` | `/system/environment` | 宿主机工具链诊断（Python/Node/Git/Java/Maven/Go/Android/Xcode/Codex） | 供设置页与 `EnvironmentDoctor` 共享 |

### 1.2 Codex 运行时与官方实时额度看板

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/settings/codex` | 读取当前执行器、审批策略、并发上限与 `codex login` 检测状态（不返回密钥原文） |
| `PUT` | `/settings/codex` | 更新配置（`cli_path` 白名单校验） |
| `POST` | `/settings/codex/test` | 连通性与只读握手 Ping 测试（`?run_ping=true`），返回实时额度快照 |
| `GET` | `/settings/codex/quota` | 实时额度看板：官方 `account/rateLimits/read` 窗口进度 + 今日/7天/累计 Token + 并发占用 + `quota.hit` 记录 |

### 1.3 全局待办收件箱（`Action Inbox`）

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/inbox` | 获取全局或按项目筛选的待办（`?status=open&item_type=`） |
| `POST` | `/inbox/{item_id}/resolve` | 统一提交人工决议：澄清回答 / 高危审批（`accept`/`decline`）/ 范围扩权（`approve_expand`/`discard_out_of_scope`/`reject`）/ 熔断提示继续 / 终验通过或一句话返修 |

### 1.4 项目与多格式无损需求摄入

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/projects/overview` | 首页多项目看板聚合（批量 `GROUP BY` 无 N+1，含 `phase`、`autonomy_mode`、`showcase_profile`、收件箱角标） |
| `POST` | `/projects` | 新建项目并创建物理隔离仓库 `DATA_ROOT/repos/proj_<id>_<slug>` |
| `GET` | `/projects/{id}` | 获取项目详情、组件工具链状态与阶段进度 |
| `PATCH` | `/projects/{id}` | 修改名称/优先级/交付期/巡航档位 `autonomy_mode`（禁直接改内部状态） |
| `DELETE` | `/projects/{id}` | 归档/删除项目并级联清理数据库记录（仓库移入隔离归档区防误删） |
| `POST` | `/projects/{id}/requirements/text` | 保存原始需求文本并生成 `toc.json`、自动提交基准分支 |
| `POST` | `/projects/{id}/requirements/upload` | 上传 `.md/.txt/.docx/.pdf/.xlsx`/图片，离线提取 `.extracted.md` + `toc.json`（空扫描 PDF 返回 `422` 告警） |
| `GET` | `/projects/{id}/requirements/toc` | 获取项目需求文档完整章节目录树与覆盖状态 |

### 1.5 流水线编排与中途纠偏

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/projects/{id}/pipeline/start` | 启动（或恢复）后台全自动流水线 |
| `POST` | `/projects/{id}/pipeline/pause` | 暂停项目流水线（不丢进度与 Worktree） |
| `POST` | `/projects/{id}/pipeline/recover` | 故障对账与失败任务恢复 |
| `POST` | `/projects/{id}/revisions` | 终验阶段提交一句话自然语言增量返修意见，自动拆解并触发文档/截图级联更新 |

### 1.6 任务、双栏 Git Diff 与运行黑匣子

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/projects/{id}/tasks` | 获取项目任务列表及 DAG 边（供 `@xyflow/react` 渲染） |
| `POST` | `/tasks/{task_id}/steer` | 任务运行中下发实时插话纠偏指令 |
| `POST` | `/tasks/{task_id}/pause` / `resume` / `cancel` | 单任务精细控制（`cancel` 触发进程树强清理） |
| `GET` | `/tasks/{task_id}/diff` | 获取任务 Worktree 相对基准的完整结构化 Unified Diff（含 `files_scope` / `healed_scope` 标记，供 `@git-diff-view/react` 渲染） |
| `POST` | `/tasks/{task_id}/review` | 人工审阅决议（`approve` / `approve_expand_scope` / `discard_extra` / `reject`） |
| `GET` | `/runs/{run_id}/logs` | 分页读取外置 `DATA_ROOT/runtime/runs/` 脱敏 JSONL 黑匣子日志 |
| `GET` | `/runs/{run_id}/snapshot` | 回放该次 `AgentRun` 的完整上下文构成清单、规则 `SHA-256` 指纹与 MCP 调用记录 |

### 1.7 产物多版本、验证证据与双轨交付包

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/projects/{id}/artifacts` | 获取按 `phase` 分组的全部产物及当前版本 |
| `GET` | `/artifacts/{id}/content` | 读取 Markdown/JSON/HTML 文本内容或安全返回图片二进制流（防路径穿越 `403`） |
| `GET` | `/artifacts/{id}/versions` | 查询该产物多版本血缘链（`v1 → v2 → v3`、`git_tag`、`content_sha256`） |
| `GET` | `/projects/{id}/verifications` | 查询平台独立 `VerificationRunner` 与只读 `Reviewer Agent` 证据记录 |
| `GET` | `/projects/{id}/showcase` | 获取可在线预览的 `delivery-showcase.html` 与定制 Demo 访问入口 |
| `POST` | `/projects/{id}/exports` | 生成双轨交付包（`bundle_type`: `client` / `audit` / `both`），敏感扫描通过后返回下载 ID |
| `GET` | `/exports/{export_id}/download` | 下载对应 Zip 交付包 |

### 1.8 知识与资产中心（模板 & 五层规范直接导入）

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/templates` | 检索模板库（支持多维匹配打分 `?project_kind=&tags=`） |
| `POST` | `/templates/import/zip` | 上传 `.zip` 模板包（防 Zip Slip/Bomb，剥离 `.git`/`.env` 后预填清单入库） |
| `POST` | `/templates/import/local` | 指定本机目录导入为复用模板 |
| `POST` | `/templates/import/git` | 浅克隆 Git URL 并剥离 `.git` 入库 |
| `POST` | `/projects/{id}/promote-template` | 将已交付的优秀项目一键反哺沉淀为平台新模板 |
| `GET` | `/policies` | 查询五层 AI 约束规则列表（支持按层级/标签筛选） |
| `POST` | `/policies/import` | 上传 `.md/.txt/.docx/.pdf` 规则文档（>3,000 字返回章节切片预览） |
| `POST` / `PUT` / `DELETE` | `/policies`、`/policies/{id}` | 在线新建、编辑、启用/禁用或删除规则（自动更新 `SHA-256` 指纹） |

### 1.9 可选远端 Git 同步与效能度量

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `PUT` | `/projects/{id}/remote-git` | 绑定项目私有远端仓库 URL（硬性校验不等于平台自身仓库） |
| `POST` | `/projects/{id}/remote-git/push` | 敏感信息阻断扫描后原生 `git push`（`force=true` 需人工审批） |
| `GET` | `/metrics/summary` | 全局效能看板聚合数据 |
| `GET` | `/projects/{id}/metrics` | 单项目耗时、介入次数、首次通过率、返工率、Token 分布详情 |

---

## 2. SSE 实时事件流协议（零轮询直推）

- **端点**：`GET /api/v1/stream/events?project_id=<id>`（不传 `project_id` 则订阅全局收件箱与多项目状态流）。
- **断线重连**：支持标准 HTTP `Last-Event-ID`（或 query `after_id`）。建连时先通过一次短查询补齐缺失增量，随后挂载至内存 `asyncio.Queue` 接受事件总线纯内存广播，**零 SQLite 轮询**。
- **优雅停机**：`lifespan` 停机时广播关闭哨兵，0.2 秒内释放所有活跃 SSE 连接，避免热重载卡死。
- **统一事件四要素格式**：

```json
{
  "id": 1042,
  "project_id": 3,
  "task_id": 18,
  "agent_run_id": 27,
  "event_type": "verification.failed",
  "severity": "warning",
  "actor": "VerificationRunner",
  "summary": "后端单测 2 个用例失败 (test_orders.py)",
  "why_reason": "订单金额计算未处理空折扣参数返回 500",
  "next_action": "已自动派发修复任务 Fix #1 (第 1/3 轮)",
  "details": { "component": "backend", "exit_code": 1 },
  "created_at": "2026-12-26T10:15:32Z"
}
```

前端按 `event_type` 精确触发 **TanStack Query** 对应 Query Key 失效刷新（如 `inbox.*` 刷新收件箱、`task.*` 刷新 DAG 与任务详情、`artifact.*` 刷新产物树），实时终端直接追加流式日志缓冲。

---

## 3. 内置本地 MCP Server（`Platform Context & Evidence MCP`）契约

### 3.1 设计红线

1. **不重复造轮子**：不封装普通文件读/写/Shell 执行（复用 Codex 原生沙箱工具）。
2. **绝不越权**：严禁暴露任何“推进阶段、合并分支、标记验证通过、修改平台配置”的写入接口。
3. **角色鉴权**：MCP 启动时通过环境变量绑定只读 `run_token` 标识本次 `agent_role`、`project_id` 与 `task_id`，非授权角色调用专用工具时返回权限错误。

### 3.2 10 个核心工具完整契约表

| 分组 | 工具名 | 允许角色 | 参数 Schema（JSON） | 返回值 Schema / 副作用 |
| :--- | :--- | :--- | :--- | :--- |
| **超长文档无损检索** | `get_document_toc` | 全部角色 | `{ "doc_id": "string" }` | `{ "title", "total_chars", "sections": [{ "section_id", "level", "title", "start_line", "end_line", "char_count" }] }` |
| | `read_document_section` | 全部角色 | `{ "doc_id": "string", "section_id": "string", "start_line"?: int, "end_line"?: int }` | `{ "section_id", "content_md", "line_range", "has_more": bool }`；自动记录已读章节用于 100% 覆盖核对 |
| | `search_project_context` | 全部角色 | `{ "query": "string", "scope": "raw_req\|spec\|policies\|all", "limit"?: int }` | `{ "matches": [{ "source", "line_no", "snippet", "score" }] }` |
| **任务契约与规则** | `get_current_task_contract` | 全部角色 | `{}` | `{ "task_key", "phase", "role", "title", "files_scope", "ac_refs", "ac_texts", "upstream_interfaces", "reject_reason" }` |
| | `query_applicable_policies` | 全部角色 | `{ "stack"?: "string", "topic"?: "string" }` | `{ "policies": [{ "id", "layer", "title", "sha256", "content_md" }] }`；自动记入本轮 `policy_snapshot` |
| **结构化语义回传** | `report_clarifications` | `requirement` | `{ "blocking_questions": [{ "id", "question", "options": [string], "impact" }], "assumptions": [{ "topic", "decision", "rationale" }] }` | `{ "accepted": true, "will_pause_for_human": bool }`；写入持久化表供平台零正则决策 |
| | `register_task_trace` | `developer`, `fixer`, `prototype`, `doc_sync` | `{ "implemented_acs": [string], "decisions": [string], "test_refs": [string], "impacted_docs": [string], "summary": "string" }` | `{ "accepted": true }`；作为人类可读任务开发志 `Txx-*.md` 的语义摘要源 |
| | `submit_qa_verdict` | `qa_reviewer`（仅只读会话） | `{ "passed": bool, "ac_audits": [{ "ac_ref", "status", "evidence" }], "defects": [{ "severity", "file", "reason", "fix_instruction" }] }` | `{ "recorded": true }`；平台据此放行封板或自动创建返工任务 |
| **观测只读查询** | `get_environment_capabilities` | `architect`, `developer`, `fixer` | `{}` | `{ "os", "tools": { "python": { "available", "version", "path" }, ... }, "missing_notes": [string] }` |
| | `get_latest_verification_failure` | `fixer`, `qa_reviewer` | `{ "component"?: "string" }` | `{ "verification_id", "failed_step", "exit_code", "stderr_tail", "junit_failures": [...], "playwright_errors": [...] }` |

---

## 4. 前端路由与组件拆分规范（单文件 ≤ 300 行）

```text
frontend/src/
├── main.tsx / App.tsx / routes.tsx          # React Router v7 路由与全局 Provider
├── api/                                     # 按领域拆分的 fetch + TanStack Query hooks
├── hooks/useEventStream.ts                  # SSE Last-Event-ID 连接与 Query 自动失效
├── pages/
│   ├── InboxAndBoardPage.tsx                # 全局 Action Inbox + 多项目看板首页
│   ├── ProjectWorkbenchPage.tsx             # 单项目工作台容器（Tab 切换，无臃肿逻辑）
│   ├── AssetsCenterPage.tsx                 # 模板导入中心 + 五层 AI 规则编辑器
│   └── SettingsPage.tsx                     # DATA_ROOT 存储管理 / Codex 额度看板 / 环境诊断
└── components/
    ├── inbox/                               # 盲区选择题卡片、高危审批卡片、终验卡片
    ├── workflow/                            # TaskDagFlow (@xyflow/react)、阶段进度条
    ├── review/                              # TaskDiffViewer (@git-diff-view/react)、范围扩权操作栏
    ├── terminal/                            # LiveRunTerminal、RunSnapshotReplayDrawer
    ├── artifacts/                           # MarkdownMermaidViewer、ScreenshotGallery、ShowcaseEmbed
    └── metrics/                             # 效能指标图表与额度进度窗口组件
```
