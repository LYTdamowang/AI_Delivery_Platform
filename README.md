# AI Delivery Platform (V2.0)

> **Agent 流水线自主交付为主，人工验证异常兜底与终验拍板为辅。**
> **每步必留痕，每阶必留可展示产物，图文码 100% 同步。**

AI Delivery Platform 是面向单人多项目并行交付场景的本地自动化软件交付工作台，以 `codex app-server` 为核心执行引擎，通过物理隔离沙箱、无损上下文引擎、独立程序质检与双层离线演示展厅，打通从原始需求摄入到可交付成品的完整闭环。

## 目录与物理隔离

- **平台源码仓库**（本仓库 `D:/AI_Delivery_Platform`）：仅包含 `backend/`、`frontend/`、`skills/`、`docs/`。
- **运行数据根目录（`DATA_ROOT`）**：与本仓库物理分离，跨平台零配置默认：
  - Windows：`D:/AI_Delivery_Data`（同盘兄弟目录，回退 `%USERPROFILE%/.ai-delivery-platform`）
  - macOS / Linux：`~/.ai-delivery-platform`
  - 可在前端 **「系统设置 → 存储与工作区」** 可视化安全切换（持久化至 `bootstrap.json`；`.env` 仅作可选开发者覆盖）。

## 端口隔离规划

| 服务 | 默认地址 |
| :--- | :--- |
| 平台后端 FastAPI | `http://127.0.0.1:18900` |
| 平台前端 Vite / UI | `http://127.0.0.1:18901` |
| 受管项目预览与 Playwright | 动态空闲端口 `20000`～`29999` |

## 快速启动

### 后端（Python 3.12 + FastAPI + Alembic）

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 18900 --reload
```

运行后端测试：

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```

### 前端（React 19 + TypeScript + Vite + Tailwind CSS）

```powershell
cd frontend
npm install
npm run dev
```

类型检查与生产构建：

```powershell
cd frontend
npm run build
```

## 工程设计基线文档索引

1. [需求规格说明书（V2.0）](docs/01-requirements-spec.md)
2. [系统总体架构、目录隔离与权责边界设计](docs/02-system-architecture.md)
3. [数据库 ER 模型与单脑状态机详细设计](docs/03-data-model-and-state-machine.md)
4. [REST API、SSE 实时流与内置本地 MCP 完整接口契约](docs/04-api-and-mcp-contract.md)
5. [全量边界情况与工程防坑设计手册（20 大深坑防御契约）](docs/05-edge-cases-and-pitfalls.md)
6. [M0～M5 垂直切片开发路线图、代码规范与硬性验收清单](docs/06-development-roadmap.md)
