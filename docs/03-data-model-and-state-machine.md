# 数据库 ER 模型与单脑状态机详细设计

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿

---

## 1. 存储与事务设计铁律

1. **引擎配置**：SQLite 3 开启 `PRAGMA journal_mode=WAL`、`PRAGMA foreign_keys=ON`、`PRAGMA busy_timeout=5000`。
2. **结构迁移**：全部表变更统一由 **Alembic** 迁移脚本管理，严禁手写 `ALTER TABLE` 兜底脚本。
3. **短事务无阻塞纪律**：严禁在持有数据库 `Session` 期间执行 `await` 外部子进程（Codex、Git、Playwright、编译测试）。标准范式为：**短事务读出快照 → 关闭会话 → 执行耗时 IO/子进程 → 新短事务原子写回结果并广播 Event**。
4. **跨平台路径纪律**：表内所有工作区文件路径一律存储**相对于客户项目仓库根目录的 POSIX 路径**（如 `docs/01-requirements/requirement-spec.md`）；平台运行期日志存储相对于 `DATA_ROOT` 的 POSIX 路径，确保整包迁往 macOS/Linux 直接可用。

---

## 2. 数据库 ER 关系图（共 11 张核心表）

```mermaid
erDiagram
    projects ||--o{ project_components : "contains"
    projects ||--o{ tasks : "schedules"
    projects ||--o{ agent_runs : "tracks"
    projects ||--o{ artifacts : "owns"
    projects ||--o{ verification_runs : "verifies"
    projects ||--o{ action_inbox_items : "escalates"
    projects ||--o{ events : "logs"
    templates ||--o{ projects : "scaffolds"
    tasks ||--o{ agent_runs : "executes"
    tasks ||--o{ verification_runs : "checks"
    tasks ||--o{ action_inbox_items : "requests"
    artifacts ||--o{ artifact_versions : "versions"
    agent_runs ||--o{ artifact_versions : "produces"
    agent_runs ||--o{ events : "emits"

    projects {
        integer id PK
        string name
        string slug
        string lifecycle_status
        string current_phase
        string autonomy_mode
        string showcase_profile
        integer priority
        datetime due_date
        string repo_rel_path
        integer template_id FK
        string remote_git_url
        datetime created_at
        datetime updated_at
        datetime completed_at
    }

    project_components {
        integer id PK
        integer project_id FK
        string component_key
        string work_dir
        string language
        string framework
        string env_status
        json toolchain_spec
    }

    tasks {
        integer id PK
        integer project_id FK
        string task_key
        string phase
        string role
        string title
        string status
        integer priority
        json depends_on_ids
        json files_scope
        json healed_scope
        json ac_refs
        boolean requires_review
        string parent_revision_of
        string worktree_rel_path
        string branch_name
        string base_commit_sha
        string merged_commit_sha
        string last_tree_hash
        integer retry_count
        integer qa_round
        text reject_reason
        datetime wake_at
        datetime created_at
        datetime updated_at
        datetime completed_at
    }

    agent_runs {
        integer id PK
        integer project_id FK
        integer task_id FK
        string executor_kind
        string agent_role
        string sandbox_mode
        string status
        string codex_thread_id
        string codex_turn_id
        json policy_snapshot
        json context_manifest
        json trace_summary
        string run_log_rel_path
        integer input_tokens
        integer output_tokens
        string error_fingerprint
        text error_message
        datetime started_at
        datetime finished_at
    }

    artifacts {
        integer id PK
        integer project_id FK
        string phase
        string artifact_kind
        string title
        string rel_path
        integer current_version
        boolean is_client_deliverable
        datetime updated_at
    }

    artifact_versions {
        integer id PK
        integer artifact_id FK
        integer produced_by_run_id FK
        integer version_no
        string content_sha256
        integer size_bytes
        json upstream_refs
        string git_tag
        datetime created_at
    }

    verification_runs {
        integer id PK
        integer project_id FK
        integer task_id FK
        string component_key
        string stage_scope
        string status
        json commands_executed
        json junit_summary
        json screenshot_checks
        json qa_verdict
        string evidence_rel_path
        string evidence_sha256
        datetime started_at
        datetime finished_at
    }

    action_inbox_items {
        integer id PK
        integer project_id FK
        integer task_id FK
        integer agent_run_id FK
        string item_type
        string status
        string title
        json payload
        json resolution
        datetime created_at
        datetime resolved_at
    }

    events {
        integer id PK
        integer project_id FK
        integer task_id FK
        integer agent_run_id FK
        string event_type
        string severity
        string actor
        text summary
        text why_reason
        text next_action
        json details
        datetime created_at
    }

    templates {
        integer id PK
        string name
        string source_kind
        string project_kind
        string showcase_profile
        json tags
        json tech_stack
        string storage_rel_path
        json manifest_json
        integer usage_count
        float success_rate
        boolean is_active
        datetime created_at
    }

    policies {
        integer id PK
        string layer
        string title
        json match_tags
        text content_md
        string content_sha256
        boolean is_enabled
        integer priority
        datetime updated_at
    }
```

---

## 3. 11 张核心表关键字段与约束说明

| 表名 | 关键枚举 / 约束 | 用途说明 |
| :--- | :--- | :--- |
| `projects` | `lifecycle_status`: `active` / `paused` / `completed` / `archived`；`current_phase`: `requirements` / `architecture` / `prototype` / `implementation` / `verification` / `delivery`（由任务图派生）；`autonomy_mode`: `auto_pilot`（默认）/ `milestone_gated` / `step_by_step`；`showcase_profile`: `web_app` / `mobile_app` / `backend_api` / `cli_or_agent` | 项目主实体与巡航模式、演示形态锚点。 |
| `project_components` | `(project_id, component_key)` 唯一；`env_status`: `ready` / `missing_tools` / `degraded_static_only` | 映射 `.delivery/toolchain.yaml` 中的多语言组件与本机探测状态。 |
| `tasks` | `(project_id, task_key)` 唯一；`status` 见第 4 节；`healed_scope` 单独记录自动愈合扩展的路径，区分于原始声明 `files_scope` | 唯一调度与验收原子单位；保存 `last_tree_hash` 用于打回实质改动校验。 |
| `agent_runs` | `agent_role`: `requirement` / `architect` / `prototype` / `developer` / `fixer` / `qa_reviewer` / `doc_sync`；`sandbox_mode`: `workspace-write` / `read-only` | 同一 Task 每次重试/修复/审计产生独立 Run；记录 `policy_snapshot` 与 `codex_thread_id` 实现审计与原地续跑。 |
| `artifacts` | `(project_id, rel_path)` 唯一；`is_client_deliverable` 控制双轨 Zip 分流 | 项目内文档、图表、截图、Demo、交付门户的统一索引。 |
| `artifact_versions` | `(artifact_id, version_no)` 唯一 | 记录每次覆盖更新的 `SHA-256`、`upstream_refs` 与关联 `git_tag`，形成血缘链。 |
| `verification_runs` | `status`: `passed` / `failed` / `degraded`；`evidence_sha256` 对 JSON 证据签名 | 平台独立 `VerificationRunner` 与只读 `Reviewer Agent` 的不可伪造验收凭证。 |
| `action_inbox_items` | `item_type`: `clarification` / `approval` / `circuit_breaker` / `final_acceptance` / `scope_conflict`；`status`: `open` / `resolved` / `cancelled` | 持久化人工待办与高危审批，彻底杜绝内存队列重启丢失。 |
| `events` | 按 `(project_id, id)` 建索引支持 `Last-Event-ID` 极速补齐 | 四要素透明可视化事件（`actor` / `summary` / `why_reason` / `next_action`）。 |
| `templates` | `source_kind`: `builtin` / `zip_upload` / `local_dir` / `git_url` / `project_promoted` | 项目模板资产注册表，记录匹配与成功率指标。 |
| `policies` | `layer`: `global` / `project_type` / `stack` / `phase` / `delivery` | 五层 AI 约束规则，变更自动重算 `content_sha256`。 |

---

## 4. 单脑任务状态机（唯一调度与验收状态流）

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> ready: depends_on_ids 全部 completed
    ready --> running: 调度器分配槽位并创建独立 Worktree
    running --> waiting_approval: 请求沙箱外高危审批或硬需求盲区
    waiting_approval --> running: 人工在 Action Inbox 决议，原回合继续
    running --> blocked_quota: 触发 QUOTA_HIT 限流(不扣重试次数)
    blocked_quota --> ready: 到达 wake_at 自动唤醒或手动恢复
    running --> verifying: Agent 回合结束，进入平台硬校验
    verifying --> awaiting_review: step_by_step/里程碑卡点/并行越界/待终验
    verifying --> merging: 免审且 Scope+Build+Test+QA 全部通过
    awaiting_review --> merging: 人工通过或批准扩权合并
    awaiting_review --> ready: 人工打回(保留 Worktree 与 codex_thread_id)
    merging --> completed: Pre-merge Rebase + 合并 + 进程树清理 Worktree
    merging --> awaiting_review: 合并冲突自动 abort，保留现场等待处理
    verifying --> ready: 校验或 QA 未过且未达上限(注入报错自动重试)
    verifying --> failed: 连续失败/错误指纹重复达熔断上限
    failed --> ready: 人工在 Action Inbox 注入提示后恢复
    running --> paused: 人工暂停
    ready --> paused: 人工暂停
    paused --> ready: 人工恢复
    completed --> [*]
```

### 4.1 合法状态迁移与关键防呆规则

| 触发事件 | 允许源态 → 目标态 | 原子副作用与防呆校验 |
| :--- | :--- | :--- |
| 依赖满足 | `pending` → `ready` | 严禁存在未 `completed` 的前置任务进入 `ready` |
| 派发执行 | `ready` → `running` | 先通过 `WorktreeGuard.verify_worktree()`；并行任务须满足 `files_scope` 无父子目录重叠 |
| 常规命令审批 | `running` → `running` | 沙箱内白名单命令毫秒级自动 `accept` 并写入 `events`，不切 `waiting_approval` |
| 真高危审批/盲区 | `running` → `waiting_approval` | 落库 `action_inbox_items` 并经 SSE 推送弹窗 |
| 触达额度上限 | `running` → `blocked_quota` | 保留 Worktree 不清理，`retry_count` 不增加，写入 `wake_at`（优先读取官方 `resetsAt`） |
| 范围校验（串行愈合） | `verifying` | 非保护文件且无并发锁定冲突 → 写入 `healed_scope` + 审计事件，放行继续 |
| 打回重做 | `awaiting_review` → `ready` | 保留 Worktree 与 `codex_thread_id`；下一轮完结时对比 `last_tree_hash` 拦截零改动敷衍 |
| 禁止回退已合并态 | `completed` ↛ `pending` | 严禁把已合并任务改回 `pending`；必须创建新任务 `parent_revision_of = <task_key>` |

---

## 5. 阶段自动封板（Stage Seal）与终验一句话返修算法

### 5.1 阶段自动封板三步法

当某 `phase` 内所有任务均为 `completed` 时，`PipelineCoordinator` 自动执行封板：
1. **实质内容门禁检查**：校验必交文档存在、字数达标、无未决占位符 `TODO`/`TBD`、Mermaid 代码块语法有效并导出高清 `.svg`/`.png`、截图满足分辨率且像素方差大于阈值（防纯白屏）。
2. **自动汇总阶段报告**：结合 SQLite `events`、任务工作志与 Git Commit 列表生成 `docs/0x-<phase>/stage-report-0x.md`（输入基线、决策摘要、变更文件统计、缺陷修复轨迹、验证证据与图表索引）。
3. **打下不可篡改 Git Tag**：在客户主仓库执行 `git tag stage/0x-<phase>-v<n>` 并记录到 `artifact_versions.git_tag`；全部通过后自动解锁下一阶段任务。

### 5.2 终验一句话增量返修（Revision Loop）与反向级联同步

当用户在终验阶段输入自然语言意见（例如：“登录页改为深色主题，导出接口增加按日期筛选”）：
1. 创建关联返修批次，生成 `Revision Task`（绑定 `parent_revision_of`），基于当前主分支最新 `HEAD` 开独立 Worktree 执行。
2. 编码合并后，平台检测实际 `git diff` 涉及的文件路径：
   - 命中后端接口/数据库/模型文件 → **自动追加 `doc_sync` 任务** 更新 `architecture.md`、`data-model.md`、`api-contract.md` 并递增 `artifact_versions`（`v1 → v2`）；
   - 命中前端页面/样式/静态原型文件 → **自动重跑 Playwright 截图** 刷新 `artifacts/screenshots/` 与 `artifacts/demo/`。
3. 自动重跑 `VerificationRunner` + `Independent QA Reviewer` 核对**“最新代码 == 最新文档 == 最新截图”**一致。
4. 重新装配 `delivery-showcase.html` 与双轨交付 Zip，再次推入 `Action Inbox` 的终验项。

---

## 6. 核心声明文件标准 Schema

### 6.1 `.delivery/toolchain.yaml`（多技术栈声明清单）

```yaml
version: 1
project_kind: web_fullstack          # web_fullstack | backend_api | cli_tool | mobile_android | mobile_ios | ai_agent
showcase_profile: web_app            # web_app | mobile_app | backend_api | cli_or_agent
skip_prototype: false
components:
  - id: backend
    work_dir: backend
    language: python
    framework: fastapi
    required_tools: ["python"]
    setup_cmd: "python -m venv .venv && .venv/bin/pip install -r requirements.txt"
    build_cmd: "python -m compileall -q src"
    test_cmd: "pytest -q --junitxml=../../artifacts/reports/backend-junit.xml"
    lint_cmd: "ruff check src"
  - id: frontend
    work_dir: frontend
    language: typescript
    framework: react-vite
    required_tools: ["node", "npm"]
    build_cmd: "npm run build"
    test_cmd: "npm test -- --run"
    preview_cmd: "npm run preview -- --port {{DYNAMIC_PORT}} --host 127.0.0.1"
    preview_health_path: "/"
    preview_routes: ["/", "/login", "/dashboard"]
```

> 注：跨平台执行时，平台会自动将 `setup_cmd` 中的 `.venv/bin/` 映射为 Windows 下的 `.venv/Scripts/`，并将 `npm`/`mvn` 解析为真实 `.cmd` 路径。

### 6.2 `docs/02-architecture/tasks.json`（开发任务 DAG 契约）

```json
{
  "version": 1,
  "phase": "implementation",
  "tasks": [
    {
      "key": "backend-core",
      "title": "后端数据库与核心接口实现",
      "role": "developer",
      "component": "backend",
      "depends_on": [],
      "files_scope": ["backend/src/", "backend/tests/"],
      "ac_refs": ["FR-01/AC-01-1", "FR-02/AC-02-1"],
      "requires_review": false
    },
    {
      "key": "frontend-ui",
      "title": "前端页面与接口联调",
      "role": "developer",
      "component": "frontend",
      "depends_on": ["backend-core"],
      "files_scope": ["frontend/src/"],
      "ac_refs": ["FR-01/AC-01-2"],
      "requires_review": false
    }
  ]
}
```
