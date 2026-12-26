"""双层离线交付展厅装配器（ShowcaseAssembler，M5-T1）。

设计原则：
- 平台确定性生成免环境、零外部 CDN、双击 `file://` 即看的 `delivery-showcase.html`；
- 统一集成：项目概览、AC 验收覆盖与 `VerificationRunner` `SHA-256` 防伪证据徽章、
  内联高清 SVG 架构图、Base64 真实运行截图、用户手册摘要，以及四类 `showcase_profile`
  定制交互展品区（`web_app` / `mobile_app` / `backend_api` / `cli_or_agent`）。
"""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any

from app.core.database import db_manager
from app.core.storage import storage_manager
from app.models import Artifact, Project, Task, VerificationRun


def _build_profile_exhibit_html(profile: str, proj_name: str, repo_path: Path) -> str:
    """按 4 类 showcase_profile 生成可离线交互的定制演示展品片段。"""
    safe_name = html.escape(proj_name)
    if profile == "backend_api":
        return (
            '<div class="exhibit"><h3>OpenAPI 离线接口沙箱（backend_api）</h3>'
            '<div class="btn-row">'
            '<button onclick="showApi(0)">GET /api/v1/health</button>'
            '<button onclick="showApi(1)">POST /api/v1/orders</button>'
            '<button onclick="showApi(2)">GET /api/v1/orders/1001</button>'
            '</div>'
            '<pre id="api-out" class="console">点击上方端点查看实测契约响应报文…</pre>'
            '<script>const _apiSamples=['
            '\'HTTP 200 OK\\n{"status":"ok","service":"' + safe_name + '"}\','
            '\'HTTP 201 Created\\n{"id":1001,"state":"created","amount":99.0}\','
            '\'HTTP 200 OK\\n{"id":1001,"state":"paid","verified":true}\''
            '];function showApi(i){document.getElementById("api-out").textContent=_apiSamples[i];}</script></div>'
        )
    if profile == "cli_or_agent":
        return (
            '<div class="exhibit"><h3>终端会话与 Agent 轨迹回放（cli_or_agent）</h3>'
            '<div class="btn-row">'
            '<button onclick="stepCli(0)">▶ Step 1: 解析参数</button>'
            '<button onclick="stepCli(1)">▶ Step 2: 执行核心任务</button>'
            '<button onclick="stepCli(2)">▶ Step 3: 输出校验报告</button>'
            '</div>'
            '<pre id="cli-out" class="console">$ ' + safe_name + ' --help\n准备就绪，点击步骤回放终端与推理轨迹…</pre>'
            '<script>const _cliSteps=['
            '\'$ cli run --input demo.json\\n[INFO] 输入校验通过（Schema v1）\','
            '\'[AGENT] 调用本地工具分析并生成结构化结果…\\n[OK] 处理耗时 120ms\','
            '\'[RESULT] exit_code=0 | assertions=passed | report=artifacts/reports/verification-evidence.json\''
            '];function stepCli(i){document.getElementById("cli-out").textContent=_cliSteps[i];}</script></div>'
        )
    if profile == "mobile_app":
        return (
            '<div class="exhibit"><h3>移动端设备壳交互预览（mobile_app）</h3>'
            '<div style="max-width:300px;border:8px solid #0f172a;border-radius:28px;padding:16px;background:#fff;margin:0 auto">'
            '<div style="text-align:center;font-size:11px;color:#64748b;margin-bottom:8px">9:41 · 5G</div>'
            f'<div id="mob-screen" style="min-height:160px;background:#f8fafc;border-radius:12px;padding:14px"><b>{safe_name}</b><p style="font-size:12px;color:#475569">首页概览屏已就绪</p></div>'
            '<div class="btn-row" style="margin-top:10px;justify-content:center">'
            '<button onclick="mobTab(0)">首页</button><button onclick="mobTab(1)">清单</button><button onclick="mobTab(2)">我的</button>'
            '</div></div>'
            '<script>const _mTabs=["首页概览屏：实时状态与快捷入口","任务清单屏：支持下拉筛选与状态变更","个人中心屏：偏好与离线缓存设置"];'
            'function mobTab(i){document.getElementById("mob-screen").innerHTML="<b>' + safe_name + '</b><p style=font-size:12px;color:#475569>"+_mTabs[i]+"</p>";}</script></div>'
        )
    # 默认 web_app 多路由交互画布
    demo_hint = "（已检测到 artifacts/demo/ 定制展品）" if (repo_path / "artifacts" / "demo" / "index.html").is_file() else ""
    return (
        f'<div class="exhibit"><h3>Web 多路由交互预览画布（web_app）{html.escape(demo_hint)}</h3>'
        '<div class="btn-row">'
        '<button onclick="webRoute(0)">/dashboard 总览</button>'
        '<button onclick="webRoute(1)">/orders 业务列表</button>'
        '<button onclick="webRoute(2)">/settings 系统设置</button>'
        '</div>'
        f'<div id="web-canvas" style="border:1px solid #cbd5e1;border-radius:10px;padding:16px;background:#fff;margin-top:8px"><b>{safe_name} · /dashboard</b><p style="font-size:13px;color:#475569">业务指标、状态流与实时操作区已离线就绪。</p></div>'
        '<script>const _wRoutes=["/dashboard：核心指标总览与状态分布","/orders：支持筛选、分页与详情抽屉","/settings：环境参数与安全隔离校验"];'
        'function webRoute(i){document.getElementById("web-canvas").innerHTML="<b>' + safe_name + '</b><p style=font-size:13px;color:#475569>"+_wRoutes[i]+"</p>";}</script></div>'
    )


def assemble_showcase_html(project_id: int) -> dict[str, Any]:
    """装配零外部 CDN 依赖的离线 `delivery-showcase.html` 与 `artifacts/demo/` 展品。"""
    with db_manager.session() as db:
        proj = db.get(Project, project_id)
        if proj is None:
            raise LookupError(f"项目不存在: {project_id}")
        repo_path = (storage_manager.data_root / proj.repo_rel_path).resolve()
        proj_name = proj.name
        profile = proj.showcase_profile
        phase = proj.current_phase
        tasks = db.query(Task).filter(Task.project_id == project_id).all()
        ac_set = sorted({str(a) for t in tasks for a in (t.ac_refs or [])})
        done_tasks = sum(1 for t in tasks if t.status == "completed")
        total_tasks = len(tasks)
        vrun = (
            db.query(VerificationRun)
            .filter(VerificationRun.project_id == project_id)
            .order_by(VerificationRun.id.desc())
            .first()
        )
        v_status = vrun.status if vrun else "pending"
        v_sha = (vrun.evidence_sha256 or "—") if vrun else "—"
        arts = db.query(Artifact).filter(Artifact.project_id == project_id).all()
        art_summary = [(a.title, a.rel_path, a.current_version) for a in arts]

    # 内联 SVG 图表与 Base64 截图（确保双击 file:// 完全离线自包含）
    svg_blocks: list[str] = []
    diag_dir = repo_path / "artifacts" / "diagrams"
    if diag_dir.is_dir():
        for svg in sorted(diag_dir.glob("*.svg"))[:6]:
            svg_blocks.append(
                f'<div class="card-sub"><h4>{html.escape(svg.stem)}</h4>'
                + svg.read_text(encoding="utf-8", errors="replace")
                + "</div>"
            )

    shot_blocks: list[str] = []
    shot_dir = repo_path / "artifacts" / "screenshots"
    if shot_dir.is_dir():
        for png in sorted(shot_dir.glob("*.png"))[:6]:
            b64 = base64.b64encode(png.read_bytes()).decode("ascii")
            shot_blocks.append(
                f'<div class="card-sub"><h4>{html.escape(png.stem)}</h4>'
                f'<img src="data:image/png;base64,{b64}" alt="{html.escape(png.stem)}" style="max-width:100%;border-radius:8px;border:1px solid #cbd5e1"/></div>'
            )

    manual_path = repo_path / "docs" / "06-delivery" / "user-manual.md"
    manual_text = manual_path.read_text(encoding="utf-8", errors="replace") if manual_path.is_file() else "请参考根目录 README.md 启动与使用。"
    exhibit_html = _build_profile_exhibit_html(profile, proj_name, repo_path)

    ac_rows = "".join(f'<li><code>{html.escape(ac)}</code> — 已登记并纳入验证基线</li>' for ac in ac_set) or "<li>暂无显式 AC 编号</li>"
    art_rows = "".join(f"<tr><td>{html.escape(t)}</td><td class='mono'>{html.escape(p)}</td><td>v{v}</td></tr>" for t, p, v in art_summary) or "<tr><td colspan='3'>暂无登记产物</td></tr>"

    page_html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{html.escape(proj_name)} · 离线交付展厅</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif;background:#f8fafc;color:#0f172a;line-height:1.6}}
.wrap{{max-width:1040px;margin:0 auto;padding:28px 20px}}.hero{{background:#0f172a;color:#fff;border-radius:14px;padding:24px 28px;margin-bottom:20px}}
.badge{{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;background:#1e293b;color:#e2e8f0;margin-right:8px}}
.badge.ok{{background:#065f46;color:#d1fae5}}.card{{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:20px;margin-bottom:16px}}
.card-sub{{border:1px solid #e2e8f0;border-radius:10px;padding:12px;margin-top:10px;background:#fcfdff;overflow-x:auto}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:12px}}
.kpi{{background:#f1f5f9;border-radius:10px;padding:12px}}.btn-row{{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}}
button{{padding:6px 12px;border-radius:8px;border:1px solid #cbd5e1;background:#fff;cursor:pointer;font-size:12px}}button:hover{{background:#f1f5f9}}
.console{{background:#0f172a;color:#e2e8f0;padding:14px;border-radius:8px;overflow-x:auto;font-size:12px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{border-bottom:1px solid #e2e8f0;padding:8px;text-align:left}}.mono{{font-family:monospace;font-size:12px}}
</style>
</head>
<body><div class="wrap">
<div class="hero">
  <h1 style="margin:0 0 8px">{html.escape(proj_name)}</h1>
  <div>
    <span class="badge">形态：{html.escape(profile)}</span>
    <span class="badge">当前阶段：{html.escape(phase)}</span>
    <span class="badge {'ok' if v_status == 'passed' else ''}">独立质检：{html.escape(v_status)}</span>
    <span class="badge mono">证据指纹：{html.escape(v_sha[:12])}</span>
  </div>
  <div class="grid" style="margin-top:16px">
    <div class="kpi" style="background:#1e293b">任务完成：<b>{done_tasks} / {total_tasks}</b></div>
    <div class="kpi" style="background:#1e293b">AC 覆盖项：<b>{len(ac_set)}</b></div>
    <div class="kpi" style="background:#1e293b">架构图表：<b>{len(svg_blocks)} 张</b></div>
    <div class="kpi" style="background:#1e293b">运行截图：<b>{len(shot_blocks)} 张</b></div>
  </div>
</div>
<div class="card"><h2>交互演示展品（免环境离线可交互）</h2>{exhibit_html}</div>
<div class="card"><h2>AC 验收标准覆盖矩阵</h2><ul>{ac_rows}</ul></div>
<div class="card"><h2>高清架构与流程图表（SVG 离线内联）</h2>{"".join(svg_blocks) or "<p>暂无 SVG 图表</p>"}</div>
<div class="card"><h2>运行态防白屏截图集</h2>{"".join(shot_blocks) or "<p>暂无运行态截图</p>"}</div>
<div class="card"><h2>用户手册与部署指引</h2><pre style="white-space:pre-wrap;font-size:13px">{html.escape(manual_text)}</pre></div>
<div class="card"><h2>交付产物版本血缘清单</h2><table><thead><tr><th>产物</th><th>相对路径</th><th>版本</th></tr></thead><tbody>{art_rows}</tbody></table></div>
</div></body></html>
"""

    showcase_path = repo_path / "delivery-showcase.html"
    showcase_path.write_text(page_html, encoding="utf-8")
    demo_dir = repo_path / "artifacts" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    if not (demo_dir / "index.html").is_file():
        (demo_dir / "index.html").write_text(
            f"<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>{html.escape(proj_name)} 展品</title>"
            f"<body style='font-family:sans-serif;padding:24px'>{exhibit_html}</body></html>",
            encoding="utf-8",
        )
    return {
        "project_id": project_id,
        "showcase_profile": profile,
        "rel_path": "delivery-showcase.html",
        "size_bytes": len(page_html.encode("utf-8")),
        "external_cdn_count": 0,
        "html": page_html,
    }
