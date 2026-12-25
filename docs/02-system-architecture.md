# 系统总体架构、目录隔离与权责边界设计

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿

---

## 1. 逻辑分层架构（四大紧耦合垂直内核）

吸取旧版按“八大中心”机械切分导致大量孤岛僵尸模块的教训，V2.0 将系统收敛为 **1 个可视化控制层 + 4 个紧耦合垂直内核层**：

```mermaid
flowchart TB
    subgraph UI["可视化控制层 (React 19 + TanStack Query + React Flow + Git Diff + Mermaid)"]
        Inbox["全局待办收件箱 (Action Inbox)"]
        Board["多项目全局看板与额度监控"]
        Workbench["单项目工作台 (DAG 图 / 实时终端 / 双栏 Diff / 产物与展厅预览)"]
        Assets["知识与资产中心 (模板与五层规则导入) / 系统与存储设置"]
    end

    subgraph K1["内核 1: 工作区与无损上下文内核"]
        Storage["StorageManager (DATA_ROOT 与 bootstrap.json 护栏)"]
        Ingest["DocumentIngestor (Word/PDF/Excel/MD 提取与 TOC)"]
        Ctx["ContextEngine (零截断预算器 / 分章拆解 / 规则指纹)"]
        AssetMgr["AssetManager (模板安全导入与五层规则切片)"]
    end

    subgraph K2["内核 2: 单脑流水线与事件内核"]
        Coord["PipelineCoordinator (唯一状态流转与自动封板引擎)"]
        Sched["GlobalResourceScheduler (跨项目并发信号量 / 限流唤醒)"]
        Bus["EventBus (SQLite 落库 + asyncio 内存队列直推 SSE)"]
    end

    subgraph K3["内核 3: 沙箱执行器运行时"]
        WT["WorktreeGuard (归属硬校验 / 自动愈合 / Pre-merge Rebase)"]
        Proc["ProcessSupervisor (Job Object / Process Group / .cmd 解析)"]
        Exec["AgentExecutor (CodexAppServer / CodexExec / Mock)"]
        MCP["Platform Context MCP (10 个只读与结构化回传工具)"]
    end

    subgraph K4["内核 4: 独立验证与双轨交付内核"]
        Env["EnvironmentDoctor (跨平台工具链诊断与动态端口池)"]
        VRun["VerificationRunner (Build/Test/Lint + Playwright 防白屏截图)"]
        QA["Independent QA Reviewer (只读新会话审计)"]
        Pack["DeliveryPackager (Mermaid 导图 / 离线展厅 / 双轨 Zip / 可选 Git 同步)"]
    end

    UI <-->|"REST API + SSE (Last-Event-ID)"| K2
    UI <-->|"REST API"| K1
    UI <-->|"REST API"| K4
    Coord --> Sched
    Coord --> Ctx
    Coord --> WT
    Coord --> Exec
    Exec <-->|"JSON-RPC 2.0 / MCP stdio"| MCP
    MCP --> Ingest
    MCP --> AssetMgr
    Exec --> Proc
    Coord --> VRun
    VRun --> Proc
    VRun --> Env
    Coord --> QA
    QA --> Exec
    Coord --> Pack
    K1 --> Bus
    K3 --> Bus
    K4 --> Bus
```

> 说明：逻辑上的四大内核在同一 FastAPI 进程内通过清晰的服务类接口协作，不引入 Redis、Celery 或微服务等重型外部运维依赖。

---

## 2. 三级物理目录隔离与端口规划

### 2.1 三级物理目录树

```text
D:/AI_Delivery_Platform/                      # [第 1 级: 平台源码仓库] 干净可公开，绝不混入客户文件
├── backend/                                  # FastAPI 后端 + Alembic 迁移 + 内置 FastMCP
├── frontend/                                 # React 19 + TypeScript + Vite 前端
├── skills/                                   # 平台内置标准化阶段 SKILL.md 与 Schema
└── docs/                                     # 平台正式设计基线文档 (01~06)

D:/AI_Delivery_Data/                          # [第 2 级: DATA_ROOT 运行数据根目录] 与平台仓库物理分离
├── db/
│   └── platform.sqlite3                      # SQLite (WAL) 唯一结构化元数据存储
├── runtime/
│   ├── runs/<project_id>/<run_id>.jsonl      # Agent 原始流式日志黑匣子 (彻底撤出客户 Git 仓库!)
│   ├── context_index/<project_id>/           # 提取的文档 TOC 索引与分章缓存
│   ├── verification/<project_id>/            # 平台独立构建/测试 stdout 与签名证据 JSON
│   ├── quarantine/                           # 异常损坏 Worktree 现场隔离备份区
│   └── exports/<project_id>/                 # 导出的对内/对客双轨 Zip 交付包
├── assets/
│   ├── templates/                            # 模板库存储 (内置种子 + 网页导入资产)
│   └── policies/                             # 五层 AI 约束规则存储 (Markdown + 元数据)
├── worktrees/
│   └── proj_<id>/task_<task_id>/             # 任务级临时 Git Worktree 沙箱 (合并后销毁)
└── repos/                                    # [第 3 级: 客户交付主仓库区] 100% 纯净项目 Git 仓库
    └── proj_<id>_<slug>/
        ├── .delivery/
        │   └── toolchain.yaml                # 多组件构建/测试/预览声明 (对客打包时剥离)
        ├── docs/
        │   ├── 01-requirements/              # raw/, requirement-spec.md, business-flows.md, stage-report-01.md
        │   ├── 02-architecture/              # architecture.md, data-model.md, api-contract.md, tasks.json, stage-report-02.md
        │   ├── 03-prototype/                 # ui-interaction-spec.md / api-demo-guide.md, stage-report-03.md
        │   ├── 04-development/               # task-logs/Txx-*.md, dev-changelog.md, stage-report-04.md
        │   ├── 05-testing/                   # test-report.md, fix-traceability-log.md, qa-audit-report.md, stage-report-05.md
        │   └── 06-delivery/                  # delivery-summary.md, coverage-matrix.md, user-manual.md, acceptance-report.md, stage-report-06.md
        ├── artifacts/
        │   ├── diagrams/                     # Mermaid 自动渲染导出的高清 .svg / .png
        │   ├── demo/                         # Agent 按 showcase_profile 定制生成的业务交互 Demo 展品
        │   ├── screenshots/                  # prototype/ 与 testing/ 真实运行态截图集
        │   └── reports/                      # JUnit XML 与测试统计图表
        ├── src/                              # 客户业务源码 (即使存在 src/runs/ 也绝对安全!)
        └── tests/                            # 客户自动化测试代码
```

### 2.2 端口隔离规划

| 服务类别 | 绑定地址与端口策略 | 设计目的 |
| :--- | :--- | :--- |
| 平台后端 FastAPI | `127.0.0.1:18900` | 避开客户项目高频默认端口 `8000`、`8080` |
| 平台前端 Vite / UI | `127.0.0.1:18901` | 避开客户项目高频默认端口 `3000`、`5173` |
| 受管项目预览与 Playwright | 动态分配 `20000`～`29999` 空闲端口 | 多项目并发截图与 Demo 预览零端口冲突 |

### 2.3 `DATA_ROOT` 解析优先级与安全护栏

配置读取优先级从高到低：
1. 环境变量 `AI_DELIVERY_DATA_ROOT`（仅限开发者命令行 `.env` 手动临时覆盖，日常无需创建 `.env`）。
2. 平台用户级引导文件 `bootstrap.json`（Windows `%LOCALAPPDATA%/ai-delivery-platform/bootstrap.json`，macOS/Linux `~/.config/ai-delivery-platform/bootstrap.json`），由前端 **「系统设置 → 存储与工作区」** 网页界面写入。
3. 跨平台零配置默认值：Windows 自动取平台源码仓库同盘兄弟目录 `AI_Delivery_Data`（如 `D:/AI_Delivery_Data`，无写权限时回退 `%USERPROFILE%/.ai-delivery-platform`）；macOS/Linux 默认 `~/.ai-delivery-platform`。

**硬安全约束**：
- 严禁把 `DATA_ROOT` 设进 `D:/AI_Delivery_Platform` 内部（含符号链接解析后校验）。
- 存在 `running` 状态任务时锁定 `DATA_ROOT` 切换。
- **Codex AI Agent 绝对无权读取或修改 `bootstrap.json`、`.env` 或平台源码目录。**

---

## 3. 宪法级权责切分全景表（平台程序 vs Codex AI Agent）

**核心原则**：确定性的隔离、转换、调度、真实验证、渲染、封板与打包 **100% 由平台代码负责**；需要语义理解与创造力的分析、设计、编码、修 Bug 与语义审计 **交给 Codex Agent**，并接受平台程序硬校验。

| 编号 | 核心能力 | 第一责任人 | 平台确定性程序职责 | Codex AI Agent 职责 |
| :---: | :--- | :---: | :--- | :--- |
| 1 | 物理隔离、`DATA_ROOT` 与路径防嵌套 | **100% 平台** | 管理物理目录、权限与防嵌套校验 | 无权介入 |
| 2 | Word/PDF/Excel 解析与 TOC 索引 | **100% 平台** | 离线解析转 `.extracted.md` + `toc.json`，拦截空扫描件 | 通过 MCP 按章读取 |
| 3 | 超长需求（>2万字）分章拆解与核对 | **平台调度 + Agent 抽取** | 按 `toc.json` 派发分章任务，核对 100% 章节覆盖率 | 逐章提取 `FR-xx` 与 `AC-xx` |
| 4 | 零静默截断预算与五层规则切片 | **100% 平台** | 计算预算、注入 TOC 警报、记录规则 `SHA-256` 指纹 | 遵循注入规范执行 |
| 5 | 进程树强清理与动态端口分配 | **100% 平台** | Win Job Object / POSIX Process Group 强杀残留孙进程；分配空闲端口 | 无感知 |
| 6 | Worktree 隔离、`.git` 校验、Rebase 与合并 | **100% 平台** | 硬校验归属、`rebase main`、合并/回滚、打 `Git Tag` | 仅在沙箱内改业务文件，不执行合并 |
| 7 | 智能审批放行与无冲突范围自动愈合 | **100% 平台** | 沙箱常规命令毫秒放行；无冲突非保护文件自动扩权并留痕 | 正常开发与测试，不无故停机 |
| 8 | 三级巡航调度与限流定时唤醒 | **100% 平台** | `PipelineCoordinator` 驱动状态机；按 `resetsAt` 自动唤醒 | 无权篡改状态 |
| 9 | 规格、架构、`toolchain.yaml`、`tasks.json` | **Agent 创作 + 平台校验** | 校验文档必填节/零 `TODO`、YAML/JSON Schema、DAG 无环 | 分析业务、架构设计、拆解任务 |
| 10 | 原型 Demo、业务源码与测试代码 | **Agent 执行** | 分配 Worktree 与任务契约 | 编写业务代码、测试与定制 Demo |
| 11 | **第一关质检**：独立构建/单测/Lint | **100% 平台** | 脱离 AI 实跑命令、校验退出码 `0`、签发防伪证据 JSON | 严禁插手门禁判定 |
| 12 | Playwright 截图与防白屏检测 | **100% 平台** | 动态端口拉起服务、截多视口图、检测 JS 报错与纯白屏 | 在 `toolchain.yaml` 声明路由 |
| 13 | Mermaid 导高清 `.svg`/`.png` | **Agent 画源码 + 平台导图** | 校验 Mermaid 语法并批量离线渲染高清图片 | 在文档中编写 Mermaid 源码 |
| 14 | **第二关质检**：AC 与防假测审计 | **平台调度只读会话 + Agent 审计** | 强开全新 `read-only` 会话，按 `submit_qa_verdict` 放行/打回 | 审查 `git diff`、测试断言与截图 |
| 15 | 有界自动修复循环 | **平台控循环 + Agent 修复** | 报错栈去重、派发 `Fix Task`、超限熔断推 `Action Inbox` | 读取报错栈定位根因修改代码 |
| 16 | 任务开发志与阶段报告封板 | **平台模板拼装 + Agent 摘要** | 自动汇总 Commit SHA、改动统计、测试数据、截图并打 Tag | 通过 MCP 提交实现与决策摘要 |
| 17 | 返修后文档与截图反向级联同步 | **平台级联 + Agent 修订** | 侦测接口/表/UI 改动，强制追加文档修订与重截图任务 | 按最新代码同步更新文档文字 |
| 18 | 离线展厅 `delivery-showcase.html` 与双轨 Zip | **100% 平台** | 用标准展厅模板装配图表/截图/Demo/覆盖矩阵并脱敏打包 | 撰写业务《用户手册》与交付摘要正文 |

---

## 4. 专项架构：双层对客演示体系（解决“统一模板如何覆盖不同项目类型”）

为了避免误解，交付演示严格拆分为**上下两层，各司其职**：

```mermaid
flowchart LR
    subgraph Shell["外层: 平台统一离线展厅外壳 (100% 平台装配)"]
        HTML["delivery-showcase.html (免环境双击即看)"]
        Nav["统一能力: 项目概览 / 高清架构图 / 设备自适应截图画廊 / 需求覆盖矩阵 / 用户手册"]
        HTML --- Nav
    end

    subgraph Exhibit["内层: 业务定制交互展品 (100% Agent 按 showcase_profile 定制开发)"]
        W["web_app: 可点击网页 SPA Demo + 桌面/平板截图"]
        M["mobile_app: 手机壳 H5 交互模拟 Demo + 移动视口截图"]
        B["backend_api: 离线 OpenAPI/Scalar 交互沙箱 + 真实报文示例"]
        C["cli_or_agent: 离线终端/对话轨迹 HTML 回放器 + 基准用例"]
    end

    W --> HTML
    M --> HTML
    B --> HTML
    C --> HTML
```

| `showcase_profile` | 适用项目类型 | Agent 定制生成的业务展品（存入 `artifacts/demo/`） | 平台展厅外壳适配呈现方式 |
| :--- | :--- | :--- | :--- |
| `web_app` | Web 网站、企业管理后台、大屏看板 | 可直接操作的真实前端页面或高保真静态交互原型 Demo | 桌面/平板宽屏画廊 + 新标签全屏交互入口 |
| `mobile_app` | Android、iOS、小程序、H5 应用 | 响应式 H5 手机端交互模拟 Demo（Android 附构建 APK 信息） | 手机边框视口模拟器预览 + 多屏滑动截图集 |
| `backend_api` | Java Spring Boot、FastAPI、Go 微服务 | 基于真实接口契约导出的离线 **OpenAPI / Scalar 交互沙箱 HTML** + 真实请求/响应录屏 JSON | 接口拓扑与在线试调式报文浏览器 + ER/时序图展示 |
| `cli_or_agent` | CLI 工具、自动化脚本、AI Agent 工作流 | 离线 **终端执行与 Agent 推理轨迹 HTML 回放器** + 典型输入/输出基准案例集 | 步进式终端/思维链播放器 + 输入输出对照卡片 |

> **关键结论**：平台“模板”绝不是用同一个网页假装不同软件，而是一本**统一的精装电子汇报画册外壳（`delivery-showcase.html`）**；画册里嵌入的**真实交互展品**完全由 Codex 针对每个具体客户项目按对应形态量身打造。

---

## 5. 最终技术栈选型清单

| 层级 | 选型 | 核心理由 |
| :--- | :--- | :--- |
| 后端框架 | **Python 3.12 + FastAPI + Pydantic v2** | 异步编排、文档解析、Playwright 与 AI 工具链生态统一，强类型校验。 |
| 存储与迁移 | **SQLite (WAL) + SQLAlchemy 2.0 + Alembic** | 单用户零运维；Alembic 取代脆弱手写 `ALTER TABLE`；预留切 PostgreSQL 路径。 |
| 实时通信 | **内存 `asyncio.Queue` Pub/Sub + SSE (`Last-Event-ID`)** | 彻底消灭旧版定时查库轮询风暴，断线重连精确补齐。 |
| AI 执行与协议 | **`codex app-server` + `codex exec` + 内置 FastMCP** | 复用登录态、官方实时额度、中途双向审批、`thread/resume` 与按章无损上下文读取。 |
| 进程与沙箱 | **Git Worktree + Windows Job Object (`ctypes`) / POSIX `os.killpg`** | 任务结束内核自动清零所有残留孙进程，彻底终结 Windows `WinError 32` 与端口泄漏。 |
| 文档解析 | **`PyMuPDF` + `python-docx` + `openpyxl`** | 离线毫秒级提取 PRD/标书/表格，保护公司内部资料不外传。 |
| 浏览器与图表 | **Playwright (Python Async) + Mermaid CLI/无头渲染** | 真实运行态截图、防白屏检测、高清 `.svg`/`.png` 架构图自动导出。 |
| 前端框架 | **React 19 + TypeScript + Vite + React Router v7 + TanStack Query v5 + Tailwind CSS** | 声明式服务端状态同步，SSE 精准失效刷新，告别旧版 1344 行上帝组件。 |
| 前端专业视图 | **`@git-diff-view/react` + `@xyflow/react` + `react-markdown` + `mermaid`** | 语法高亮双栏代码 Diff、交互式任务 DAG 拓扑图、文档与图表原位渲染。 |

---

## 6. 核心架构决策记录（ADR-001 ～ ADR-007）

| 编号 | 决策主题 | 最终结论 | 否决的备选方案及原因 |
| :--- | :--- | :--- | :--- |
| **ADR-001** | 数据与存储隔离 | 物理分离 `DATA_ROOT`，`platform.sqlite3` (WAL) + Alembic + 相对 POSIX 路径 | 否决继续存放在平台源码仓库内（诱发 Git 穿透与跨平台路径失效） |
| **ADR-002** | 单脑流水线模型 | 6 阶段派生容器 + Task 唯一调度/验收原子态，默认 `auto_pilot` | 否决 11 态线性阶段机与任务级状态机双轨并行（导致冲突与卡死） |
| **ADR-003** | 核心 AI 执行引擎 | 主采用 `codex app-server` 按沙箱生命周期管理，保留 `AgentExecutor` 抽象与只读审计会话隔离 | 否决全局跨目录单例长驻进程（导致 Windows 目录句柄锁死与竞态强杀） |
| **ADR-004** | MCP 工具边界 | 仅内置 10 个“文档按章检索/契约拉取/结构化语义回传/环境观测”工具 | 否决用 MCP 封装普通文件读写或暴露阶段推进/验收通过接口（重复且越权） |
| **ADR-005** | 进程与端口治理 | 内核级 Job Object / Process Group 强杀进程树；端口统一 `18900`/`18901`/`20000-29999` | 否决仅 `proc.terminate()` 杀父进程（导致 `uvicorn`/`node` 孙进程变孤儿占句柄） |
| **ADR-006** | 多技术栈与质检 | 项目内 `.delivery/toolchain.yaml` + 平台独立 `VerificationRunner` + 只读 `Reviewer Agent` | 否决全局数据库写死 Adapter 枚举与仅检查 `test-report.md` 是否存在 |
| **ADR-007** | Git 协作与交付 | Local-First Git + 原生双栏 Diff 为主；远端同步可选且基于原生 `git push` | 否决每小任务强制提 GitHub PR 及强依赖 `gh` CLI（拖慢主流程且受外网制约） |
