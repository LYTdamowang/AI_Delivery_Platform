# 里程碑 M5 阶段验收报告（双层离线交付展厅 + 双轨 Zip + 远端 Git + 三大基准栈终验）

- **标签版本**：`v2.0-m5`（正式定版 `2.0.0`）
- **日期**：2026-12-26
- **总体状态**：通过（M0～M5 全量回归 **`44/44 passed`**，前端构建 `v2.0.0` **`0` 错误**，全仓行数红线 **`0` 违例**）

---

## 1. 交付模块清单

| 模块 | 核心文件 | 职责与防坑覆盖 |
| :--- | :--- | :--- |
| `M5-T1` 双层离线交付展厅 | `backend/app/services/showcase_assembler.py` | 生成零外部 CDN 依赖、双击 `file://` 即看的 `delivery-showcase.html`，支持 `web_app` / `mobile_app` / `backend_api` / `cli_or_agent` 四类交互展品与内联 SVG/Base64 截图。 |
| `M5-T2` 双轨 Zip 与密钥阻断 | `backend/app/services/export_packager.py` | 强制密钥正则/私钥头/`.env` 阻断扫描（`P-20`）；`client` 洁净包剔除 `runs/`、`task-logs/`、`stage-report-*.md`；`audit` 包包含完整脱敏审计血缘。 |
| `M5-T3` 原生 Git 远端同步 | `backend/app/services/remote_git_sync.py` | 零 `gh` CLI 依赖，硬性阻断绑定平台自身仓库 URL（`422`），推送前密钥扫描，`force=True` 强制经 Action Inbox 二次审批。 |
| `M5-T4` 效能度量看板 | `backend/app/services/metrics_service.py`、`backend/app/api/delivery.py`、`EfficiencyMetricsPanel.tsx`、`DeliveryExportPanel.tsx` | 聚合首次通过率、模板复用率、介入次数、返工次数及按角色 Token 分布。 |
| `M5-T5` 三大基准栈终验 | `backend/tests/test_m5_benchmark_e2e.py` | 真机实跑 `Python/Web`、`Java 17 + Maven 3.9 离线 JUnit`、`Python CLI/Agent` 及 `Go`/`iOS` 优雅降级。 |

---

## 2. 三大基准技术栈终验矩阵

| 用例 | 技术栈与形态 | 实测结论 |
| :--- | :--- | :--- |
| **E2E-A** | `Python 3.12 + Web`（`web_app`） | 6 阶段 `auto_pilot` → 真实 `pytest` 退出码 `0` 签发 `evidence_sha256` → 阶段封板与 Tag → 增量返修级联更新 `v1 → v2` → 离线展厅零 CDN 且 `client.zip` 洁净无泄漏。 |
| **E2E-B** | `Java 17 + Maven 3.9.14`（`backend_api`） | Windows 真实调用 `mvn.cmd -B -o test`（`D:\Maven\repository` 离线缓存 `junit-jupiter:5.12.2` + `junit-platform-launcher:1.12.2` + `maven-surefire-plugin:3.5.6`），先拦截错误断言（`P-15`，`failures >= 1`），修复后实跑转绿且 JUnit XML `failures == 0` → 生成 OpenAPI 离线交互沙箱。 |
| **E2E-C** | `Python CLI/Agent`（`cli_or_agent`）+ `Go`/`iOS` | CLI 单测通过并输出终端轨迹回放展品；Windows 缺失 `go` 与 `xcodebuild` 准确降级 `degraded_static_only` 无死循环。 |
