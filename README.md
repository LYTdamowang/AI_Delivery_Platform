# AI Delivery Platform V2.0

面向单人/小团队的 **Agent 流水线自主交付平台**（`Agent 自主执行为主，人工验证与关键决策为辅`）。全面吸收 V1 失败教训重建，做到物理目录隔离、无损超长上下文、进程树内核清理、双层独立质检、每步留痕封板与免环境离线交付展厅。

## 核心架构亮点

- **物理隔离与零污染**：平台源码与运行数据彻底分离（Windows 默认 `D:\AI_Delivery_Data`，网页可配且运行期锁防热切）；客户代码 `src/runs/` 不再与平台日志撞车。
- **无损上下文与 10 工具只读 MCP**：`PyMuPDF`/`python-docx`/`openpyxl` 离线转 `.extracted.md` + `toc.json`；空白扫描 PDF 硬拦截；超长文档/规则零截断切片。
- **单脑 6 阶段流水线 + DAG 调度**：默认 `auto_pilot` 全自动巡航；Kahn 环检测、串行越界自动愈合（`P-11`）、Pre-merge `git rebase` 安全合并（`P-12`）、打回 `codex_thread_id` 续跑与 Tree Hash 防零改动校验（`P-14`）。
- **双层无人质检与阶段自动封板**：独立 `VerificationRunner` 实跑真实构建/测试退出码与 JUnit XML 签发 `evidence_sha256`（防伪造报告 `P-15`），`Pillow` 防白屏校验（`P-16`），`error_fingerprint` 熔断（`P-17`），阶段自动产出报告与 `stage/0x-*` Git Tag。
- **双层离线展厅与双轨导出**：免环境零外链 `delivery-showcase.html`（支持 `web_app` / `mobile_app` / `backend_api` / `cli_or_agent` 四类交互展品）、对客洁净包 vs 审计归档包、密钥阻断扫描（`P-20`）、可选原生 `git push`。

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
