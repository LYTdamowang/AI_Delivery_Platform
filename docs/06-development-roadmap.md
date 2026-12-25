# M0～M5 垂直切片开发路线图、代码规范与硬性验收清单

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿（审批通过后再启动 M0 编码）

---

## 1. 防腐化工程纪律（全程强制执行）

1. **垂直切片先行**：绝不再出现旧版“先孤立写 8 套模块不对接主干”的反模式；每个里程碑结束时必须是**前后端联调跑通、测试全绿、可直接演示验证的完整闭环**。
2. **文件体积红线**：后端单个 Python 模块 **≤ 400 行**；前端单个 React 组件 **≤ 300 行**。超限即刻拆分，杜绝出现 1344 行上帝组件。
3. **原子化 Git 提交**：严禁把多模块改动打包进一个大提交。按 `<type>(<scope>): <中文描述>` 逐模块提交。
4. **文档即契约**：所有架构/接口/状态变更先更新 `docs/` 对应文档再改代码；每个功能测试须覆盖 `01-requirements-spec.md` 的 `AC-xx-y` 及 `05-edge-cases-and-pitfalls.md` 的 `P-xx` 防坑用例。

---

## 2. 六大里程碑垂直任务拆分（M0 ～ M5）

### M0：物理隔离地基与防坑内核（预计 4～5 天）

**目标**：先把物理目录隔离、数据库迁移、零轮询事件总线、内核级进程树清理与 Worktree 硬校验焊死，并完成故障注入单测。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M0-T1` | 后端/前端工程骨架与端口隔离 | 初始化 `backend/`（`18900`，FastAPI + SQLAlchemy 2.0 + Alembic 初始 11 表迁移）与 `frontend/`（`18901`，React 19 + TS + Vite + Tailwind + TanStack Query + React Router）。 |
| `M0-T2` | `StorageManager` 与存储设置页 | 跨平台 `DATA_ROOT` 自动默认、`bootstrap.json` 读写、防嵌套与运行期防热切护栏；前端「系统设置 → 存储与工作区」页面。（覆盖 `P-05`/`P-06`） |
| `M0-T3` | 零轮询 `EventBus` 与 SSE | SQLite 短事务落库 + `asyncio.Queue` 广播 + `Last-Event-ID` 补齐 + 优雅停机信号。（覆盖 `P-19`） |
| `M0-T4` | `ProcessSupervisor` 进程树内核 | Windows Job Object (`ctypes`) / POSIX `os.killpg` 强杀孙进程、跨平台 `.cmd`/`.bat` 可执行解析、`20000-29999` 动态空闲端口池。（覆盖 `P-03`/`P-04`/`P-05`） |
| `M0-T5` | `WorktreeGuard` 防坑沙箱 | 物理外置 Worktree、`GIT_CEILING_DIRECTORIES`（`os.pathsep`）、`verify_worktree()` 归属硬校验、损坏现场 `quarantine/` 备份、`.gitattributes` LF 约束与大小写冲突预检。（覆盖 `P-01`/`P-02`/`P-07`） |

**M0 硬性验收门禁**：
- 故障注入单测通过：派生长期休眠孙进程后取消，1 秒内孙进程存活为 0 且立即删除 Worktree 零 `WinError 32`。
- 删除 Worktree `.git` 文件后准确抛 `WorktreeCorruptedError` 并保留备份，不穿透平台仓库。
- 业务目录 `src/runs/scheduler.py` 完整保留不受干扰。

---

### M1：无损上下文引擎 + `codex app-server` 最小闭环（预计 5～6 天）

**目标**：打通多格式无损文档摄入、10 工具内置只读 MCP 与真实 `codex app-server` 联调。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M1-T1` | `DocumentIngestor` 多格式解析 | `PyMuPDF`/`python-docx`/`openpyxl` 离线转 `.extracted.md` + 章节 `toc.json`、空白扫描件 PDF 硬拦截。（覆盖 `P-08`） |
| `M1-T2` | 内置 10 工具 `Platform Context MCP` | 基于 FastMCP 实现全部 10 个只读/结构化回传工具与角色鉴权令牌，绝不暴露状态推进接口。（覆盖 `P-08`/`P-09`） |
| `M1-T3` | `ContextEngine` 零静默截断预算器 | 按阶段精准组装 Prompt、超预算自动切 TOC 引导 MCP 分章读取、>2万字分章抽取与 100% 章节覆盖校验、规则指纹记录。（覆盖 `P-08`/`P-09`） |
| `M1-T4` | `CodexAppServerExecutor` 与智能审批 | 重构 `codex app-server`（纳入 `ProcessSupervisor`、告别全局死锁单例）、实现沙箱常规命令毫秒自动放行、官方实时额度读取、`thread/resume` 续跑、备选 `CodexExec` 与 `MockExecutor`。（覆盖 `P-10`/`P-14`） |
| `M1-T5` | 设置页额度看板与单任务实时终端 | 前端完成 Codex 连通性/额度进度条、单任务实时流式输出与审批弹窗联调。 |

**M1 硬性验收门禁**：
- 使用本机真实 `codex app-server` 喂入 **3 万字长需求 `.docx`/`.md`**，末尾条款 100% 被抽取读取。
- 验证沙箱内 `pytest` 自动放行不停机；沙箱外危险操作弹窗拒绝后同回合无缝继续。

---

### M2：单脑 6 阶段流水线 + DAG 调度 + 双栏 Diff 评审（预计 6～7 天）

**目标**：打通端到端主干流程、默认 `auto_pilot` 无人巡航、全局 `Action Inbox` 与专业代码评审视图。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M2-T1` | `PipelineCoordinator` 单脑编排内核 | 统一 6 阶段容器推进、三级巡航档位（默认 `auto_pilot`）、`report_clarifications` 歧义度分流、终验一句话 `Revision Task` 派生。（覆盖 `P-13`） |
| `M2-T2` | DAG 导入与安全合并引擎 | `tasks.json` 校验与拓扑排序、串行无冲突 `files_scope` 自动愈合、并行冲突留现场、Pre-merge Rebase、`last_tree_hash` 返工实质改动校验。（覆盖 `P-11`/`P-12`/`P-14`） |
| `M2-T3` | 全局 `Action Inbox` 与项目看板 | 持久化收件箱 API 与前端置顶待办卡片（盲区选择题、高危审批、冲突处理、终验操作）。 |
| `M2-T4` | 单项目工作台专业视图 | `@xyflow/react` 交互式 DAG 拓扑图、`@git-diff-view/react` 双栏语法高亮 Diff 评审、`react-markdown` + `mermaid` 产物查看器、实时插话 `steer` 入口。 |

**M2 硬性验收门禁**：
- 跑通首个端到端项目（需求 → 架构与 `tasks.json` → 编码 → 合并）：模拟串行任务顺手改 `main.py` 自动愈合；模拟打回加中文注释验证 `thread/resume` 低 Token 原地修改。

---

### M3：多技术栈工具链 + 双层无人质检与阶段自动封板（预计 6～7 天）

**目标**：全面兑现“AI 执行，程序验证”、防假测、防白屏截图与阶段自动留痕封板。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M3-T1` | `.delivery/toolchain.yaml` 与 `EnvironmentDoctor` | 多组件模型落库、跨平台工具链探测与缺失优雅降级（如 Windows 下 iOS 提示）。（覆盖 `P-04`/`P-07`） |
| `M3-T2` | 独立 `VerificationRunner` | 脱离 AI 实跑构建/测试/Lint、解析 JUnit XML、签发防伪 `verification-evidence.json`。（覆盖 `P-15`） |
| `M3-T3` | Playwright 自动截图与 Mermaid 导图 | 动态端口拉起预览、捕获 JS 报错、图像方差防纯白屏检测、批量离线导出高清 `.svg`/`.png` 图表。（覆盖 `P-05`/`P-16`） |
| `M3-T4` | 只读 `Reviewer Agent` 与有界自愈循环 | 全新 `read-only` 会话核对 AC 与防空壳测试、错误栈指纹去重有界自动修复与熔断转 `Action Inbox`。（覆盖 `P-15`/`P-17`） |
| `M3-T5` | 阶段自动封板与变更反向联动 | 每任务自动生成 `task-logs/Txx-*.md`、每阶段实质内容校验 + `stage-report-0x.md` + `Git Tag`、接口/UI 返修级联重刷文档与截图。（覆盖 `P-13`） |

**M3 硬性验收门禁**：
- 防作弊对抗通过：伪造 `test-report.md` 声称全绿但单测真实失败时，门禁硬拦截并自动驱动修复至退出码 `0`。
- 自动导出清晰非白屏的真实运行态截图与高清 `.svg`/`.png` 架构图/ER 图。

---

### M4：知识资产直接导入中心 + 多项目并发与限流唤醒（预计 4～5 天）

**目标**：提供模板与五层规则的开箱即用网页导入入口，释放单人多项目并行吞吐量。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M4-T1` | 模板直接导入中心 | 内置标准种子模板 + `.zip` 安全导入（防 Zip Slip/Bomb，自动剥离 `.env`/`.git`）/本地目录/Git URL 导入 + 已完成项目一键反哺转模板。（覆盖 `P-20`） |
| `M4-T2` | 五层 AI 约束规则管理中心 | `.md/.txt/.docx/.pdf` 上传、>3,000 字智能标题切片、在线编辑启停与 `SHA-256` 版本指纹审计。（覆盖 `P-09`） |
| `M4-T3` | `GlobalResourceScheduler` 与限流唤醒 | 跨项目并发信号量与优先级/交期排序、`QUOTA_HIT` 保留 Worktree 置 `blocked_quota` 并按 `resetsAt` 自动定时唤醒。（覆盖 `P-18`） |
| `M4-T4` | 崩溃重启对账恢复 | 服务启动时对照 SQLite 与磁盘 Worktree 状态安全恢复中断任务与持久化待办。（覆盖 `P-19`） |

**M4 硬性验收门禁**：
- 同时启动 3 个异构项目稳定并发推进；模拟 `QUOTA_HIT` 不丢现场并按定时器唤醒；恶意 Zip 路径穿越与 `.env` 100% 拦截清洗。

---

### M5：双层离线交付展厅 + 双轨 Zip + 效能看板与基准栈终验（预计 4～5 天）

**目标**：打磨最终对内归档与对客演示成品，完成三大基准技术栈全链路实测验收。

| 编号 | 任务 | 核心产出与覆盖防坑项 |
| :--- | :--- | :--- |
| `M5-T1` | 四类 `showcase_profile` 展品规范与装配器 | 统一离线展厅模板 `delivery-showcase.html`（免环境双击即看），无缝嵌入 `web_app`/`mobile_app`/`backend_api`/`cli_or_agent` 四类定制 Demo 与高清图表/截图/覆盖矩阵/用户手册。 |
| `M5-T2` | 双轨 Zip 打包与敏感阻断扫描 | 一键导出「对内全过程证据归档包」与「对客洁净交付包」，强制密钥与私钥头阻断扫描。（覆盖 `P-20`） |
| `M5-T3` | 可选原生 `git push` 远端同步 | 绑定私有仓库、仓库分离硬校验、推送前敏感扫描、`force push` 二次审批（不强依赖 `gh` CLI）。（覆盖 `P-20`） |
| `M5-T4` | 交付效能度量看板 | 交付周期、介入次数、首次通过率、返工次数、模板复用率、Token 分布可视化与报告导出。 |
| `M5-T5` | 三大基准技术栈全链路回归验收 | 执行下文第 3 节全部端到端基准测试并输出正式验收报告。 |

---

## 3. 三大基准技术栈端到端验收测试矩阵

| 验收用例 | 基准栈 | 关键验收断言 |
| :--- | :--- | :--- |
| **E2E-A** | `Python 3.12 FastAPI + React/TS (Vite)`（`web_app`） | `auto_pilot` 无人值守跑通 6 阶段 → 双组件真实构建/单测全绿 → 动态端口 Playwright 截图无白屏 → 终验提一句话改主题自动返修并级联更新截图与 `v2` 文档 → 双击 `delivery-showcase.html` 离线浏览正常，对客 Zip 零 `runs/` 与密钥泄漏。 |
| **E2E-B** | `Java + Maven 3.9 (Spring Boot / JUnit)`（`backend_api`） | Windows `mvn.cmd` 正常解析执行 → 模拟编译/单测失败触发自动修复至退出码 `0` → 产出离线 OpenAPI/Scalar 可交互 API 沙箱与真实报文录屏嵌入 `delivery-showcase.html`。 |
| **E2E-C** | `Python CLI / AI Agent`（`cli_or_agent`）+ `Go/iOS` 诊断 | CLI 项目生成终端/轨迹回放展品；`Go` 与 `iOS` 项目在当前 Windows 本机由 `EnvironmentDoctor` 准确报出缺失工具链指引与优雅降级策略，无死循环报错。 |
