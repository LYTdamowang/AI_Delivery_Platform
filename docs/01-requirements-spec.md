# 需求规格说明书（V2.0 正式基线版）

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿（文档基线确认前不启动业务编码）
- **平台源码根目录**：`D:/AI_Delivery_Platform`（仅含 `backend/`、`frontend/`、`skills/`、`docs/`）
- **运行数据根目录（`DATA_ROOT`）**：跨平台零配置默认（Windows `D:/AI_Delivery_Data`，macOS/Linux `~/.ai-delivery-platform`）

---

## 1. 背景、旧版失败复盘与两大核心设计哲学

### 1.1 业务背景

公司单人每月独立承接并交付 **5～10 个客户项目**，开发过程高度依赖 OpenAI Codex，覆盖从原始需求分析到可交付成品的全流程（部署上线与服务器运维除外）。项目类型和技术栈不固定，涵盖 Web 全栈、企业管理后台、后端 API、CLI/AI Agent 工具、Android/iOS 移动端等。交付物同时面向公司内部管理留档与外部客户演示（由专门交付人员面向客户展示）。

### 1.2 旧版项目（`AIProjectDeliveryPlatform`）核心失败教训

基于旧版 36 次 Git 提交、全量源码审计与真机故障报告（`F-01`～`F-12`），重构必须彻底杜绝以下根因：

1. **先堆孤岛零件、主干未打通**：按“八大中心”先造出 8 套孤立模块，但主链路长期未通，后期在旧结构上强行叠补丁引发崩盘。
2. **双脑状态机精神分裂**：项目级 `*_review` 伪阶段与任务级 `review` 状态并存，推进逻辑散落 3 处且相互绕过门禁。
3. **平台运行数据与客户仓库物理混杂**：平台日志写入客户目录 `runs/` 诱发启发式删文件黑名单误伤业务代码；Worktree `.git` 损坏时向上穿透平台主仓库或静默跳过校验丢改动。
4. **上下文静默截断与打回失忆**：硬编码切片丢弃末尾需求与尾部规则；Word/PDF 上传后仅存二进制未提取文本；打回重做未传 `codex_session_id` 导致重新读取全库浪费 Token。
5. **伪“程序验证”与人工点击地狱**：只检查 `test-report.md` 文件是否存在而不实跑测试；把真实 Codex 锁死并发为 1 且每小步强制停机等待人工点击。

### 1.3 两大核心设计哲学（贯穿全架构）

#### 哲学一：Agent 流水线自主交付为主，人工验证异常兜底与终验拍板为辅

- **默认 `auto_pilot` 全自动巡航**：无阻塞歧义的常规项目从需求摄入一路自动跑到测试全绿、截图完成、交付包就绪，仅在**阻塞性业务盲区、真高危越界操作、自动修复熔断、最终成品终验** 4 类场景呼叫人工。
- **双层无人质检门禁**：在交给人终验前，流水线内部依次经过 **① 平台独立 `VerificationRunner` 程序硬验证**（实跑构建/测试/Lint/Playwright 截图并签发防伪证据）与 **② 独立 `read-only` 会话 `Reviewer Agent` 语义审计**（逐条核对 AC、防 `assert True` 空壳测试、核对文档截图与代码一致），将 80%～90% 的低级返工消灭在后台。
- **全局 `Action Inbox`（需我处理收件箱）**：用户同时管理 5～10 个项目时无需逐个盯盘，只需异步处理全局收件箱中聚合的待办与成品终验。
- **终验一句话增量返修**：终验不满意时直接输入自然语言修改意见，流水线自动拆出 `Revision Task` → 编码 → 复测 → 重截图 → 刷新交付包，再次提交终验。

#### 哲学二：每步必留痕，每阶必留可展示产物，图文码 100% 同步

- **阶段自动封板（Stage Seal）**：每个阶段结束由平台执行**实质内容校验**（非空壳/无 `TODO`/Mermaid 语法合法/截图非纯白屏）→ 自动生成有血有肉的 `stage-report.md` → 自动打下 `Git Tag` 快照定格历史。
- **四维立体留痕**：① 结构化事件流（SQLite `events`）；② 外置执行黑匣子（`DATA_ROOT/runtime/runs/` JSONL + Prompt 与规则哈希快照）；③ 人类可读每步任务开发志（`docs/04-development/task-logs/Txx-*.md`）；④ 产物多版本血缘链（`v1 → v2 → v3`）。
- **变更反向级联同步**：代码微调或终验返修涉及接口/表结构/UI 时，平台强制追加文档同步任务与 Playwright 重截图步骤，杜绝“改代码忘改文档”。
- **双轨交付包与双层演示体系**：对内导出全过程审计归档包（含返工轨迹与工作志）；对外导出洁净交付演示包（含平台装配的统一离线展厅 `delivery-showcase.html` + Agent 按项目类型定制生成的交互 Demo 展品）。

---

## 2. MoSCoW 需求边界

| 优先级 | 范围内容 |
| :--- | :--- |
| **Must Have（V2.0 必做核心闭环）** | 物理隔离存储与 `DATA_ROOT` 可视化配置；多格式无损需求摄入与 TOC/MCP 上下文引擎；单脑 6 阶段流水线与三级巡航档位（默认 `auto_pilot`）；`codex app-server` 执行器 + 智能分级审批 + `thread/resume` 续跑；跨平台进程树强清理（Job Object / Process Group）与安全 Git Worktree 沙箱；双栏 Git Diff 评审与无冲突 `files_scope` 自动愈合；`.delivery/toolchain.yaml` 多组件工具链与双层无人质检修复闭环；四维留痕 + 四类 `showcase_profile` 自适应 Demo 展品 + `delivery-showcase.html` 离线展厅 + 双轨 Zip 交付包。 |
| **Should Have（原生预留并在 M4/M5 落地）** | 知识与资产中心（内置种子库 + 网页直接导入模板 `.zip`/本地目录/Git URL + 已完成项目一键反哺转模板 + 五层 AI 约束规则上传/切片/在线编辑启停）；可选远端 Git 同步（原生 `git push` 为主，敏感扫描 + 仓库分离硬校验）；交付效能度量看板。 |
| **Won't Have（V2.0 明确不做，严禁蔓延）** | 多人账号登录与 RBAC 权限体系；SaaS 云端多租户部署；远程 Mac 编译集群调度（仅预留 `ExecutionTarget` 接口，Windows 上遇到 iOS 项目优雅降级为代码生成+静态检查）；每个小任务强制创建远端 GitHub PR；自研或微调大模型。 |

---

## 3. 功能需求明细与验收标准（FR-01 ～ FR-11）

### FR-01 多项目管理、三级巡航档位与全局待办收件箱（`Action Inbox`）

- 项目具备 4 个宏观生命周期态：`active`、`paused`、`completed`、`archived`，外加派生自任务图的 6 阶段进度 `phase`（`requirements` → `architecture` → `prototype` → `implementation` → `verification` → `delivery`）。
- 提供项目级可随时切换的 **3 级巡航档位（`autonomy_mode`）**：
  - `auto_pilot`（**默认**）：全自动无人值守跑通全流程，仅在阻塞性需求盲区、沙箱外高危审批、自动修复熔断、最终成品终验 4 类事件暂停呼叫人工。
  - `milestone_gated`：在“需求+架构联合拍板”与“最终交付终验”2 个里程碑暂停等待人工确认。
  - `step_by_step`：每个任务完成后暂停等待人工查阅双栏 Git Diff 确认。
- 全局首页置顶 **`Action Inbox`（需我处理收件箱）**，聚合所有项目的 4 类待办信号：需求硬盲区选择题、高危操作审批、熔断异常接管、就绪项目终验。
- **AC-01-1**：可同时管理至少 10 个 `active` 项目，首页一屏清晰展示各项目 `phase`、巡航档位、任务完成率与异常标记。
- **AC-01-2**：`Action Inbox` 数据持久化于 SQLite，后端重启后待办与审批请求零丢失。
- **AC-01-3**：支持在 `auto_pilot` 项目的终验界面提交一句话自然语言返修意见，系统自动生成 `Revision Task` 闭环复测并重新推送终验。

### FR-02 物理隔离工作区与 `DATA_ROOT` 安全存储配置

- 平台源码仓库（`D:/AI_Delivery_Platform`）与运行数据根目录（`DATA_ROOT`）彻底物理分离，平台自身运行日志、SQLite 数据库、临时 Worktree、导出 Zip 严禁写入客户项目 Git 仓库。
- **首次启动跨平台零配置自动适配**：Windows 默认取平台仓库同盘兄弟目录 `AI_Delivery_Data`（如 `D:/AI_Delivery_Data`，无写权限回退 `%USERPROFILE%/.ai-delivery-platform`）；macOS/Linux 默认 `~/.ai-delivery-platform`。
- **网页端可视化修改主入口**：在「系统设置 → 存储与工作区」支持查看磁盘占用、各子目录路径并安全切换 `DATA_ROOT`，配置持久化于 `bootstrap.json`（`.env` 仅作开发者命令行可选手动覆盖）。
- **安全红线**：① 硬性拦截把 `DATA_ROOT` 设入平台源码仓库内部（防 Git 穿透）；② 后台存在 `running` 任务时锁定路径切换按钮（防热切损坏）；③ 受管项目 AI Agent 物理隔离，绝对无权读写平台任何配置文件。
- **AC-02-1**：客户项目源码内新建 `src/runs/scheduler.py` 并运行流水线，合并后文件 100% 保留，不被任何缓存清理或忽略逻辑误伤。
- **AC-02-2**：将 `DATA_ROOT` 设为 `D:/AI_Delivery_Platform/sub` 时后端返回 `422` 明确拦截；有任务 `running` 时切换返回 `409` 拦截。
- **AC-02-3**：数据库内所有工作区文件引用均采用相对 POSIX 路径，不硬编码盘符。

### FR-03 多格式无损需求摄入与三层上下文引擎

- **摄入层**：支持直接粘贴文本及上传 `.md` / `.txt` / `.docx` / `.pdf` / `.xlsx` / 图片文件。后端即时使用离线解析器（`PyMuPDF`、`python-docx`、`openpyxl`）生成 `docs/01-requirements/raw/<name>.extracted.md` 与章节目录树 `toc.json` 并提交入客户主仓库基准分支。
- **空白扫描件拦截**：若 `.pdf` 提取纯文本少于 20 字符，即时告警提示用户补充文字说明或 OCR 文本，严禁静默放行。
- **组装层（零静默截断）**：严禁使用固定字符数硬切片丢弃末尾需求或尾部规则。未超预算时明确标注 `[完整全文 · 共 N 字]`；超预算时注入 `[完整章节目录 TOC + 强制按章读完指令]`，引导 Agent 通过内置 MCP 无损分块读完。
- **超长需求（>20,000 字）分章抽取**：自动按 `toc.json` 拆分为“分章批次抽取 → 汇总规格书 → 100% 章节覆盖率程序核对”两阶段流水线。
- **按阶段精准路由**：`requirements` 阶段读原始材料；`architecture` 阶段读确认后的 `requirement-spec.md` 与环境快照；`implementation` 阶段仅注入本任务契约（目标文件范围 + 关联 `FR/AC` + 上游接口摘要）。
- **AC-03-1**：上传一份 3 万字 `.docx`/`.md` 需求文档（含末尾隐藏关键条款），最终产出的 `requirement-spec.md` 覆盖率达 100%，不遗漏末尾条款。
- **AC-03-2**：上传仅含图片的空白扫描 PDF 时，接口立即返回明确告警，不触发空跑。
- **AC-03-3**：每次 `AgentRun` 保存完整 Prompt 构成摘要、注入规则 `SHA-256` 版本指纹及是否触发按章读取的审计记录。

### FR-04 单脑 6 阶段流水线、任务 DAG 编排与全局多项目调度

- 由唯一内核 `PipelineCoordinator` 负责全部状态流转，杜绝多处重复编排逻辑。
- 项目固定 6 阶段容器（`requirements` → `architecture` → `prototype` → `implementation` → `verification` → `delivery`）；`Task` 是唯一调度与验收原子单位。
- `tasks.json` 导入时强制执行 Schema 校验、依赖引用存在性校验与 DFS 环检测。
- **跨项目并行优先**：默认允许不同项目间无冲突并行执行（如项目 A 在运行验证、项目 B 在做需求分析、项目 C 在等待终验）；同项目内编码任务默认按拓扑串行，仅在声明了互不相交的组件目录且接口契约已冻结时才开启并行 Worktree。
- **全局并发与额度控制**：基于信号量限制全局并发 `AgentRun` 数与优先级/交付期限排序；识别 `QUOTA_HIT` 后保留 Worktree 置为 `blocked_quota`（不扣重试次数），依据官方 `resetsAt` 时间戳自动设后台定时器唤醒续跑。
- **AC-04-1**：后端强制重启后，运行中或待审批任务按 SQLite 与磁盘 Worktree 对账恢复，可无缝续跑。
- **AC-04-2**：模拟 `QUOTA_HIT` 后任务不失败、不清空 Worktree，到达重置时间自动恢复执行。
- **AC-04-3**：循环依赖或缺失依赖键的 `tasks.json` 在导入阶段被 `422` 拒绝。

### FR-05 `codex app-server` 执行运行时、智能分级审批与会话续跑

- 核心默认执行器为 `CodexAppServerExecutor`（双向 JSON-RPC 2.0 over stdio），同时在 `AgentExecutor` 抽象下保留无状态 `CodexExecExecutor` 与离线 `MockExecutor`。
- 复用本机 `codex login` 登录态，不读取、不复制凭据文件；API Key 仅作为可选后备。未登录时明确引导执行 `codex login`，不静默降级。
- **按沙箱生命周期管理进程**：告别跨目录全局常驻死锁单例，全部子进程纳入 `ProcessSupervisor`（Windows Job Object / POSIX Process Group）管理，任务结束或取消 1 秒内清理整棵进程树释放目录句柄。
- **协议级权限隔离**：编码/修复会话使用 `sandbox="workspace-write"`；独立质检 `Reviewer Agent` 强制开启全新 `thread/start` 并锁死 `sandbox="read-only"` 与 `approvalPolicy="never"`。
- **智能分级审批**：拦截 `item/*/requestApproval` 时，沙箱内常规构建/测试/虚拟环境命令（`pip/pytest/npm/mvn/go test`、本地只读 `git`）由平台策略引擎毫秒级自动放行并记审计事件；仅沙箱外路径写入、全局安装、高危删除或敏感网络外发才写入 `Action Inbox` 等待人工决议，用户决策后**同一次回合无缝继续**。
- **会话续跑与实质改动校验**：`awaiting_review` 打回或自动修复时保留原 Worktree，并传入上一轮 `codex_session_id` 调用 `thread/resume` 原地延续上下文（线程失效时自动注入上一版 `git diff` 摘要兜底）；重跑结束后比对 Worktree Tree Hash，若零改动则判定返工无效并显式拦截。
- **实时插话纠偏（Steer）**：允许用户在任务运行中从前端下发纠正提示，无需强杀任务从头来过。
- **AC-05-1**：执行中途触发沙箱内 `pytest` 请求时自动毫秒级放行不停机；触发删除沙箱外文件请求时挂起并推入 `Action Inbox`，点击拒绝后原回合继续处理。
- **AC-05-2**：同一 Task 打回要求“为模块补齐中文注释”时，复用 `codex_session_id` 原地修改，Token 消耗显著低于全量重写，且通过 Tree Hash 实质变更校验。
- **AC-05-3**：关闭或刷新前端页面完全不影响后台任务运行与事件落库。

### FR-06 安全 Git Worktree 沙箱、无冲突范围愈合与双栏 Git Diff 评审

- 每个写入型任务分配独立临时 Worktree（`DATA_ROOT/worktrees/proj_<id>/task_<task_id>/`）与独立分支 `task/<task_id>`。
- **双重 `.git` 归属硬校验**：所有 Git 命令注入跨平台 `GIT_CEILING_DIRECTORIES`（分隔符用 `os.pathsep`）；操作前执行 `verify_worktree()` 校验 `.git` 存在且 `git rev-parse --git-common-dir` 精确指向目标客户主仓库，损坏时抛 `WorktreeCorruptedError` 并备份残留文件至隔离区，绝不静默返回成功或穿透平台仓库。
- **软/硬分级 `files_scope` 治理**：
  - 受保护核心文件硬拦截；
  - 串行任务（或并行下目标文件未被其他运行中任务锁定）合理修改共享入口文件（如 `main.py`、`package.json`）且验证通过时，**自动愈合扩展 `files_scope` 并记入变更日志**，不打断无人值守；
  - 并行冲突越界时不删 Worktree，进入 `awaiting_review` 高亮标记，支持人工一键「批准扩权合并」/「仅丢弃越界文件合并其余」/「打回重构」。
- **Pre-merge Rebase 与已合并任务修订约束**：合并入主分支前自动在 Worktree 内执行 `git rebase main` 及快速预检，冲突则自动 `rebase --abort` 停在 `awaiting_review`。已合并（`completed`）任务禁止直接退回 `pending`，必须派生关联 `Revision Task` 或显式 `git revert` 任务。
- **原生双栏 Git Diff 评审视图**：前端使用 `@git-diff-view/react` 渲染语法高亮的增删行对比，替代旧版全文截断 `<pre>`。
- **AC-06-1**：人为删除某 Worktree 内 `.git` 文件后触发校验，系统抛出 `WorktreeCorruptedError` 并将残留目录备份，绝不扫描到 `D:/AI_Delivery_Platform`。
- **AC-06-2**：并行任务冲突时自动中止合并并保留全部现场代码，不丢失任何一行已编写源码。

### FR-07 多技术栈声明式工具链与双层无人质检修复闭环

- 取消全局死板的数据库 Adapter 枚举表，改为每个客户项目内置声明式清单 `.delivery/toolchain.yaml`（支持 1～N 个异构 Component，独立定义 `work_dir`、`language`、`framework`、`required_tools`、`setup_cmd`、`build_cmd`、`test_cmd`、`lint_cmd`、`preview_cmd`、`preview_routes`、`showcase_profile`）。
- **`EnvironmentDoctor` 宿主机环境诊断**：启动前与方案阶段自动探测本机工具链版本与完整路径（自动兼容 Windows `.cmd`/`.bat` 包装器）；遇到缺失环境（如未装 `go` 或 Windows 上遇 iOS `xcodebuild`）时明确提示并优雅切换为“代码生成 + 静态检查模式”，绝不盲目报错死循环。
- **动态端口预览隔离**：平台在 `20000-29999` 范围内分配空闲端口拉起客户预览服务，避开 `3000`/`5173`/`8000`/`8080` 及平台端口 `18900`/`18901`。
- **双层无人质检门禁**：
  1. **第一关 `VerificationRunner`（100% 平台确定性程序）**：脱离 AI 独立执行各组件 `build_cmd`、`test_cmd`、`lint_cmd`（解析真实退出码与 JUnit XML），若含页面或交互 Demo 则用 Playwright 实测关键路由、捕获 JS `pageerror`/HTTP 500、截图并做**像素方差防纯白屏检测**，最终签发防伪 `verification-evidence.json`（含执行命令、时间戳、退出码与产物哈希）。
  2. **第二关 `Independent QA Reviewer`（全新 `read-only` 会话 Agent）**：不共享编码记忆，独立审查 `requirement-spec.md` AC 条款、真实 `git diff`、测试断言代码与截图，通过 MCP `submit_qa_verdict` 提交审计结论。发现空壳测试、占位符或文档脱节时直接打回返工（上限 2 轮）。
- **有界自动修复闭环**：第一关或第二关未通过时自动提取精准报错栈/缺陷工单生成 `Fix Task`（含错误栈指纹去重防原地打转）；连续失败达上限（默认 3 轮）触发熔断并推送至 `Action Inbox`。
- **AC-07-1**：防作弊测试——在单测必败项目中人为写入伪造的 `test-report.md` 声称“全部通过”，平台门禁依然硬拦截并自动派发 `Fix Task` 修复直至真实退出码为 `0`。
- **AC-07-2**：Playwright 遇到空页面或纯白屏加载页时被防白屏算法判定失败，不放入正式截图集。

### FR-08 全生命周期四维留痕、自适应演示展品与双轨交付包

- **四维立体留痕**：SQLite `events`（含 `actor/summary/why_reason/next_action` 四要素）、外置 `runtime/runs/*.jsonl`、每合并任务自动生成的 `docs/04-development/task-logs/Txx-*.md`（及总表 `dev-changelog.md`）、`artifact_versions` 多版本血缘链（`v1 → v2 → v3`）。
- **阶段自动封板（Stage Seal）**：每阶段收尾校验文档必填章节、字数底线、零 `TODO`/占位符、Mermaid 语法有效、截图非白屏，自动汇总生成 `stage-report-0x.md` 并打下 `stage/0x-<phase>-v<n>` Git Tag。
- **双格式图表导出**：自动将文档中的 Mermaid 架构图/流程图/时序图/ER 图批量渲染导出为高清 `.svg` 和 `.png` 至 `artifacts/diagrams/`。
- **四类自适应 `showcase_profile` 业务演示展品（由 Agent 针对具体客户业务定制）**：
  - `web_app`：桌面/平板多视口真实截图 + 可直接交互的 Web Demo；
  - `mobile_app`：手机壳视口截图 + 响应式 H5 交互模拟 Demo（Android 附 APK 构建元数据）；
  - `backend_api`：离线单文件 OpenAPI/Scalar 可交互接口沙箱 HTML + 真实请求/响应录屏 JSON + 架构/ER 图；
  - `cli_or_agent`：离线终端运行实录/Agent 对话轨迹 HTML 回放器 + 基准输入输出用例集。
- **统一离线交付展厅 `delivery-showcase.html`（由平台确定性装配）**：使用零依赖单目录网页模板，把项目概览、高清架构图、按设备自适应截图轮播、内嵌的定制交互 Demo 入口、需求覆盖矩阵、测试统计与用户手册装订成一个**交付人员在无开发环境的办公电脑上双击即可演示**的离线门户。
- **双轨 Zip 交付包**：
  - **对内全过程证据归档包**：含原始需求、历史多版本文档、全部 `stage-report`、每步开发工作志、缺陷修复追踪链、Git 提交摘要与效能统计。
  - **对客洁净交付与演示包**：含 `delivery-showcase.html`、定制 Demo、高清图表与截图、终版文档与用户手册、100% 纯净业务源码（剥离返工草稿、平台内部文件与 `.delivery/` 配置），通过敏感密钥阻断扫描后输出。
- **AC-08-1**：对客交付包解压后零 `runs/`、零 `.env`/私钥、零平台配置泄漏，双击 `delivery-showcase.html` 离线无外网可正常浏览全部图表、截图、手册与覆盖矩阵。
- **AC-08-2**：纯后端 API 或 CLI 项目仍能生成完整可交互/可回放的演示展品与 `delivery-showcase.html`，无视觉空白。
- **AC-08-3**：变更返修涉及 UI 或接口时，自动触发对应文档版本递增（`v1 → v2`）与最新截图刷新。

### FR-09 企业知识资产中心（内置种子库 + 网页直接导入）

- **项目模板库（3 种网页直接导入入口）**：
  1. 拖拽上传 `.zip` 模板包：隔离区安全解压（硬防 Zip Slip 与 Zip Bomb），自动剥离 `.git/`、`node_modules/`、`.venv/`、`.env` 等垃圾与敏感文件，自动识别语言/框架预填 `template.manifest.yaml` 确认入库。
  2. 指定本机现有项目目录导入（含**将平台上已交付的优秀项目一键反哺沉淀为新模板**）。
  3. Git 仓库 URL 浅克隆（`--depth=1`）并剥离 `.git` 后入库。
- 匹配规则采用多维确定性打分（项目类型、技术栈、组件结构、标签、历史成功率），匹配结果可人工确认或自动推荐。
- **五层 AI 约束文档库**：支持上传 `.md` / `.txt` / `.docx` / `.pdf`，挂载至 `global` / `project_type` / `stack` / `phase` / `delivery` 五层并绑定触发标签。导入超过 3,000 字的大规范时提示并辅助按标题切片。网页支持在线编辑、启用/禁用，每次变更自动生成 `SHA-256` 版本指纹留痕。
- **AC-09-1**：上传含 `../../evil.txt` 路径穿越条目或 `.env` 文件的恶意 `.zip` 模板包时，系统安全拦截穿越条目并剔除 `.env` 敏感文件。
- **AC-09-2**：每次 `AgentRun` 可精准回溯当次注入的所有规则条目与 `SHA-256` 指纹。

### FR-10 可选远端 Git 同步

- 平台核心开发评审流为 **Local-First Git**（本地分支 + Worktree + 双栏 Diff 视图）。
- 提供项目级可选同步至远端 GitHub / GitLab / Gitee 私有仓库的能力，底层以原生 **`git push` 为核心**（不强依赖 `gh` CLI）。
- 推送前强制执行：① 工作区位于 `DATA_ROOT/repos/` 校验；② 目标 remote 禁止等于平台自身仓库 URL（仓库分离硬约束）；③ 敏感密钥与 `.env`/私钥阻断扫描；④ `force push` 必须人工二次审批。
- **AC-10-1**：尝试把受管项目推送到平台自身仓库 remote 或工作区含 `sk-` / 私钥文件时，100% 阻断并明确报错，不静默回退。

### FR-11 交付效能度量看板

- 自动统计单项目与全局核心指标：单项目端到端交付周期、人工介入次数（按收件箱类型细分）、自动质检拦截与自愈次数、首次验证通过率、返工次数、文档完整率、模板复用率、Token 总消耗与分阶段消耗分布。
- **AC-11-1**：所有指标支持按项目与时间范围聚合查询，并可导出脱敏后的 JSON/Markdown 汇总报告。

---

## 4. 三大实测验收基准技术栈（结合本机已探测环境）

经本机只读探测，当前已安装：`Python 3.12`、`Node.js & npm`、`Git`、`Codex CLI`、`Java`、`Maven 3.9.14`；未安装：`go`、`gh` CLI。首批验收锁定以下 3 套基准项目：

| 基准代号 | 技术栈与项目形态 | 对应的 `showcase_profile` | 重点验证目标 |
| :--- | :--- | :--- | :--- |
| **基准栈 A** | `Python 3.12 FastAPI + React/TypeScript (Vite)` 全栈双组件 Web 管理台 | `web_app` | 异构双组件 `.delivery/toolchain.yaml`、动态端口预览 `20000-29999`、Playwright 多视口防白屏截图、全流程 `auto_pilot` 与终验返修级联更新。 |
| **基准栈 B** | `Java + Maven 3.9 (Spring Boot / JUnit)` 企业编译型后端 API | `backend_api` | Windows `.cmd` 包装器解析（`mvn.cmd`）、强类型编译门禁、JUnit XML 解析、报错自动修复闭环、离线 OpenAPI/Scalar 交互沙箱展品生成。 |
| **基准栈 C** | `Python CLI / AI Agent 工具` + `Go / iOS` 缺失工具链模拟项目 | `cli_or_agent` | 免 UI 项目的终端实录回放展品生成；验证本机缺失 `go` 与 `xcodebuild` 时 `EnvironmentDoctor` 精准诊断引导与优雅降级不死循环。 |

---

## 5. 非功能需求

1. **跨平台一致性**：Windows 开发、macOS/Linux 无缝部署；严禁业务代码使用平台硬编码分隔符或绝对路径。
2. **可维护性红线**：后端单文件 ≤ 400 行，前端单组件 ≤ 300 行，严格按职责垂直分层，拒绝上帝组件。
3. **安全性与资产防外泄**：沙箱隔离、禁任意命令注入（默认 `shell=False`）、路径遍历阻断、日志/产物/交付包统一脱敏与敏感扫描；公司内部资产不进平台公开仓库。
4. **高性能与零假死**：SSE 采用纯内存队列直推，禁止数据库轮询风暴；SQLite 开启 WAL 与短事务纪律，严禁持锁 `await` 子进程。
