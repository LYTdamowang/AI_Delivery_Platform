# AI Delivery Platform V2.1

面向单人/小团队的 **Agent 流水线自主交付平台**（`Agent 自主执行为主，人工验证与关键决策为辅`）。全面吸收 V1 失败教训与 V2.0 实机体验反馈重建：自适应响应式布局、以受管项目为主体的总览看板、类 Codex App 的项目实时对话与执行控制台、ChatGPT OAuth 与自定义 API Key 双模式清晰分离、物理目录隔离与无损上下文。

## 核心架构亮点

- **响应式项目工作台与实时 Codex 对话控制台**：自动适配不同屏幕尺寸（侧栏可收起，窄屏抽屉菜单）；首页以受管项目卡片为主体（含进度、实时状态、Token/产物/质检摘要与条件待办）；项目页内直接流式呈现思考、命令输出、文件改动、内联审批/提问与 `turn/steer` 实时插话。
- **双模式 Codex 连接管理**：明确分离 **模式一：ChatGPT 官方账号 OAuth 登录** 与 **模式二：自定义 / 第三方 API Key**（平台托管隔离存储于 `DATA_ROOT/db/codex_api_profiles.json`，前端脱敏零明文泄露，并兼容 `codex-cli 0.180+` `wire_api = "responses"`）。
- **物理隔离与零污染**：平台源码与运行数据彻底分离（Windows 默认 `D:\AI_Delivery_Data`，网页可配且运行期锁防热切）；客户代码 `src/runs/` 不再与平台日志撞车。
- **无损上下文与 10 工具只读 MCP**：`PyMuPDF`/`python-docx`/`openpyxl` 离线转 `.extracted.md` + `toc.json`；空白扫描 PDF 硬拦截；超长文档/规则零截断切片；启动 `codex app-server` 时自动注入平台 MCP。
- **单脑 6 阶段流水线 + DAG 调度**：默认 `auto_pilot` 全自动巡航；Agent 自主适配工作区依赖并可主动上报 OS 硬限制；Kahn 环检测、串行越界自动愈合（`P-11`）、Pre-merge `git rebase` 安全合并（`P-12`）与 Windows `WinError 32` 清理韧性。
- **双层无人质检与双层离线展厅**：独立 `VerificationRunner` 实跑真实构建/测试退出码与 JUnit XML 签发 `evidence_sha256`（`P-15`），`Pillow` 防白屏校验（`P-16`），阶段自动封板与 `stage/0x-*` Git Tag，免环境离线 `delivery-showcase.html` 与双轨 Zip 导出（`P-20`）。

## 快速启动

### 一键启停（推荐）

- **Windows 双击**：
  - 启动前后端并自动打开工作台：[start-platform.bat](start-platform.bat)
  - 精准停止前后端并释放 `18900` / `18901` 端口：[stop-platform.bat](stop-platform.bat)
- **PowerShell CLI（含状态与重启）**：
  ```powershell
  .\scripts\platform.ps1 start       # 启动（加 -NoBrowser 可跳过自动开浏览器）
  .\scripts\platform.ps1 status      # 查看前后端健康状态、PID 与日志目录
  .\scripts\platform.ps1 restart     # 一键重启
  .\scripts\platform.ps1 stop        # 精准停止（绝不误杀其他 python/node 进程）
  ```
- **macOS / Linux**：
  ```bash
  ./scripts/platform.sh start        # 支持 --no-browser
  ./scripts/platform.sh status
  ./scripts/platform.sh restart
  ./scripts/platform.sh stop
  ```

> 运行时 PID 元数据与日志默认隔离存放在仓库外（Windows: `%LOCALAPPDATA%\AIDeliveryPlatform\launcher\`；macOS/Linux: `~/.ai-delivery-platform/launcher/`），不会污染 `git status`。

### 手动调试启动

```powershell
# 1. 启动后端 (127.0.0.1:18900)
cd D:\AI_Delivery_Platform\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18900

# 2. 启动前端 (127.0.0.1:18901)
cd D:\AI_Delivery_Platform\frontend
npm.cmd run dev
```

- 前端工作台：`http://127.0.0.1:18901`
- 后端 OpenAPI：`http://127.0.0.1:18900/docs`

## 里程碑与验收总表

| 标签 | 里程碑 | 阶段验收报告 |
| :--- | :--- | :--- |
| `v2.0-m0` | 物理隔离地基、11 表迁移、SSE 总线、进程树内核与 WorktreeGuard | [m0-stage-report.md](docs/stage-reports/m0-stage-report.md) |
| `v2.0-m1` | 无损文档摄入、10 工具 MCP、ContextEngine 与受管 `codex app-server` | [m1-stage-report.md](docs/stage-reports/m1-stage-report.md) |
| `v2.0-m2` | 单脑 6 阶段流水线、DAG 调度、双栏 Diff 评审与增量返修派生 | [m2-stage-report.md](docs/stage-reports/m2-stage-report.md) |
| `v2.0-m3` | 多技术栈探测降级、防伪 VerificationRunner、防白屏导图与自动封板 | [m3-stage-report.md](docs/stage-reports/m3-stage-report.md) |
| `v2.0-m4` | 知识资产直接导入中心、多项目并发调度、限流唤醒与崩溃对账 | [m4-stage-report.md](docs/stage-reports/m4-stage-report.md) |
| `v2.0-m5` | 双层离线交付展厅、双轨 Zip、原生 Git 同步、效能看板与三大基准栈终验 | [m5-stage-report.md](docs/stage-reports/m5-stage-report.md) |
