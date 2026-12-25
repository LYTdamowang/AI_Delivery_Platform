# 全量边界情况与工程防坑设计手册（20 大深坑防御契约）

- **文档版本**：v2.0-baseline
- **状态**：待评审定稿
- **定位**：每一条防御契约均对应旧版真实事故或未来多技术栈高频必踩深坑，须在对应里程碑编写自动化故障注入回归测试。

---

## 总览索引

| 分类 | 覆盖编号 |
| :--- | :--- |
| Git、Worktree 与文件系统隔离 | P-01 ～ P-06 |
| 跨平台（Windows → macOS）与端口 | P-04、P-05、P-07 |
| 超长上下文与多格式文档摄入 | P-08、P-09 |
| Codex 会话、智能审批与额度调度 | P-10、P-14、P-18 |
| 范围治理、合并冲突与图文码一致 | P-11、P-12、P-13 |
| 独立质检、防作弊、防白屏与熔断 | P-15、P-16、P-17 |
| 崩溃恢复、热重载与安全防外泄 | P-19、P-20 |

---

## 逐条防御契约明细

### P-01｜平台 `runs/` 日志与客户业务 `src/runs/` 目录撞车误删
- **触发场景**：客户项目本身包含名为 `runs/`、`tmp/` 或其他常用英文目录的业务模块。
- **旧版教训**：日志写进 `<workspace>/runs/` 污染 `git status`，被迫维护 `_IGNORABLE_CACHE_PARTS` 按目录名黑名单删除未跟踪文件，导致合法业务代码被误删或逃逸范围检查。
- **确定性防御**：① 平台运行日志 100% 物理外置至 `DATA_ROOT/runtime/runs/<project_id>/<run_id>.jsonl`；② **彻底废除**启发式按名删文件逻辑，变更判定唯一依据客户项目自身的 `.gitignore` 与 `git status --porcelain`。
- **回归用例**：创建含 `src/runs/scheduler.py` 的项目执行全流程，验证合并后文件完整保留且正常受范围校验约束。

### P-02｜空壳 Worktree（`.git` 丢失）向上穿透或静默跳过丢代码
- **触发场景**：异常中断或手动清理导致 Worktree 目录残余空壳（无 `.git` 文件）。
- **旧版教训**：曾出现 `git status` 向上穿透命中平台主仓库误报 19 个越界文件；后续补丁直接 `if not (wt / ".git").exists(): return True` 又变为静默漏检与丢代码。
- **确定性防御**：① 所有 Git 子进程注入跨平台 `GIT_CEILING_DIRECTORIES`（多路径用 `os.pathsep` 拼接）；② 每次操作前调用 `WorktreeGuard.verify_worktree()` 核验 `.git` 存在且 `git rev-parse --git-common-dir` 精确指向目标客户主仓库 `.git`；③ 异常时抛 `WorktreeCorruptedError` 并将残留目录完整移入 `DATA_ROOT/runtime/quarantine/` 备份告警，**绝不静默返回成功**。
- **回归用例**：测试中人为删除 Worktree `.git` 文件，验证系统抛异常并保留备份，绝不扫描到 `D:/AI_Delivery_Platform`。

### P-03｜Windows 目录句柄锁死（`WinError 32`）与测试孤儿孙进程泄漏
- **触发场景**：Codex 或测试命令启动了 `uvicorn` / `node` / 预览服务，任务结束或取消后子孙进程未退，永久占死目录句柄与端口。
- **旧版教训**：`git worktree remove` 频繁报 `Permission denied`，被迫引入无锁后台线程强杀全局共享 `app-server` 引发竞态杀新任务。
- **确定性防御**：在 `ProcessSupervisor` 中为每次任务执行与质检命令创建独立内核容器：**Windows 使用 Job Object（`ctypes` Win32 API 设置 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）**，**macOS/Linux 使用 `start_new_session=True` + `os.killpg`**。任务结束、超时或取消时内核 100% 强制收割整棵进程树后再删除 Worktree。
- **回归用例**：故意启动会派生长期休眠孙进程的测试脚本，验证取消后 1 秒内孙进程存活数为 0 且 Worktree 当场成功删除（零 `WinError 32`）。

### P-04｜Windows `.cmd`/`.bat` 批处理包装器在 `shell=False` 下执行失败
- **触发场景**：本机探测到 `mvn.cmd`、`npm.ps1/.cmd`、`codex.cmd` 等包装脚本，在 Python `subprocess.run(shell=False)` 下直接传裸名会报 `FileNotFoundError`。
- **确定性防御**：`ProcessSupervisor` 封装统一 `resolve_executable(name)`，在 Windows 优先 `shutil.which` 解析完整路径（匹配 `.exe`/`.cmd`/`.bat`），并对 `.cmd`/`.bat` 显式通过 `cmd.exe /c` 参数列表安全调用（不开启自由字符串拼接防注入），禁用未经转义的 `shell=True`。
- **回归用例**：在 Windows 下通过 `ProcessSupervisor` 成功调用 `mvn.cmd --version`、`npm --version` 与含中文参数的模拟命令。

### P-05｜平台服务端口与客户项目默认端口撞车
- **触发场景**：90% Python/Node 客户项目默认监听 `8000`/`3000`/`5173`/`8080`，易与平台自身冲突。
- **确定性防御**：平台后端固定 `127.0.0.1:18900`，前端固定 `127.0.0.1:18901`；客户项目预览与 Playwright 统一由端口池动态分配 `20000`～`29999` 空闲端口并注入 `{{DYNAMIC_PORT}}`。
- **回归用例**：同时启动 2 个全栈基准项目预览，验证端口互不冲突且不干扰 `18900`/`18901`。

### P-06｜`DATA_ROOT` 误设进平台源码仓库或运行期热切目录
- **触发场景**：用户在设置页误将 `DATA_ROOT` 指向 `D:/AI_Delivery_Platform` 子目录，或在任务执行中切换存储根目录。
- **确定性防御**：后端 `resolve()`（含符号链接展开）校验禁止嵌套或等于平台源码仓库；全局存在 `running` 任务时返回 `409` 锁定切换。
- **回归用例**：API 提交嵌套路径返回 `422`；模拟有 `running` 任务时切换返回 `409`。

### P-07｜Windows 开发 → macOS 部署跨平台换行符与大小写重名坑
- **触发场景**：在 Windows/macOS（大小写不敏感）生成了 `User.py` 与 `user.py` 或 CRLF 换行导致 Linux/Mac CI 与 diff 错乱。
- **确定性防御**：所有新建客户仓库默认写入 `.gitattributes`（`* text=auto eol=lf`）；数据库仅存相对 POSIX 路径；提交前扫描暂存区是否存在大小写碰撞路径并预警；虚拟环境路径按 OS 自动映射 `.venv/Scripts` vs `.venv/bin`。
- **回归用例**：构造含大小写重名文件清单验证预检拦截；导出记录检查零硬编码盘符。

### P-08｜超长 Word/PDF/Excel 需求静默截断与空白扫描件假摄入
- **触发场景**：客户提交 5 万字招标书或纯图片扫描版 PDF。
- **旧版教训**：硬编码 `[:8000]` 静默丢失末尾需求；Word/PDF 未提取纯文本导致 Codex 看不见内容。
- **确定性防御**：摄入即用 `PyMuPDF`/`python-docx`/`openpyxl` 离线生成 `.extracted.md` + `toc.json`；PDF 提取文本 `< 20` 字立即拦截告警；超预算禁止截断，改喂 TOC 引导 MCP 分章读取；超过 20,000 字自动触发分章批次抽取并校验 100% 章节已读。
- **回归用例**：3 万字文档末尾关键条款 100% 被抽取；空白图片 PDF 上传返回 `422` 告警。

### P-09｜超长企业规范文档切尾丢失尾部硬约束
- **触发场景**：公司导入的 AI 约束规范超长。
- **确定性防御**：规则分为 5 层按阶段与技术栈精准切片注入；导入 >3,000 字文档时辅助按标题拆分为子规则卡片；永不执行粗暴尾部字符截断；超预算发出警告并暴露 `query_applicable_policies` MCP 供按需检索。
- **回归用例**：验证 10,000 字规则拆分后尾部铁律在目标阶段仍被完整注入且 `SHA-256` 可审计。

### P-10｜`codex app-server` 常规命令频繁弹窗卡死无人值守流水线
- **触发场景**：Codex 执行 `pytest`、`npm run build`、`mvn test` 时触发 `requestApproval`。
- **确定性防御**：智能审批策略引擎校验请求命令的工作目录是否严格限定于当前 Worktree 且匹配常规安全命令白名单（项目虚拟环境 `pip/pytest`、`npm/mvn/go test`、本地只读 `git`），命中则毫秒级自动 `accept` 并写入审计事件；仅沙箱外路径写入、全局系统安装、高危删除或外发请求才挂起推入 `Action Inbox`。
- **回归用例**：沙箱内 `pytest` 自动放行不停机；访问沙箱外目录请求准确挂起等待人工决议。

### P-11｜串行任务合理修改共享入口文件误触发删库
- **触发场景**：开发模块需顺手在 `main.py` 注册路由或在 `package.json` 添加依赖，超出初始预估 `files_scope`。
- **旧版教训**：旧版一刀切判 `failed` 并删除整个 Worktree，毁掉几百行已写代码。
- **确定性防御**：① 串行执行或目标文件未被其他运行中任务锁定时（且非受保护文件），验证全绿即自动愈合记录进 `healed_scope` 并继续合并；② 确属并行冲突越界时不删 Worktree，停在 `awaiting_review` 供一键扩权/局部丢弃/打回。
- **回归用例**：串行任务额外修改 `src/app/main.py` 后验证自动愈合并记录审计事件；并行冲突时保留代码等待决策。

### P-12｜并行 Worktree 基线漂移冲突与隐性语义破坏
- **触发场景**：任务 A 先合并入 `main`，任务 B 随后合并导致代码冲突或接口签名不兼容。
- **确定性防御**：合并前在任务 B 的 Worktree 内执行 `git rebase main` 并重跑对应组件快速编译与单测预检，通过才 fast-forward 合并；冲突则自动 `git rebase --abort` 停在 `awaiting_review` 标注冲突文件。
- **回归用例**：构造两并行分支改同一行代码，验证自动 `abort` 并保留完整工作现场。

### P-13｜已合并任务误回滚与终验返修导致“图文码脱节”
- **触发场景**：用户对已完成项目提出微调，或想返工某个已合并模块。
- **确定性防御**：严禁把 `completed` 任务直接改回 `pending`；统一创建关联 `Revision Task`（带 `parent_revision_of`），合并后自动根据 `git diff` 路径级联触发 `doc_sync` 文档版本递增（`v1 → v2`）与 Playwright 重截图刷新。
- **回归用例**：修改前端样式后验证自动刷新截图并递增对应产物版本号。

### P-14｜打回重做漏传 `codex_session_id` 失忆或零改动敷衍
- **触发场景**：评审打回要求补充中文注释或边界处理，AI 重读全库或仅改空白应付。
- **旧版教训**：`F-09` 中未传递 `codex_session_id` 导致单次白烧 34 万 Token 且只加 2 行英文注释。
- **确定性防御**：打回重做保留原 Worktree 并强制传递上一轮 `codex_thread_id` 调用 `thread/resume`（失效时自动附带上一版 `git diff` 摘要兜底）；完结时比对 Worktree Tree Hash，若实质文件零变更则拦截重跑结果。
- **回归用例**：验证打回调用中确实携带上一轮 `threadId`；模拟零改动返回时被硬拦截。

### P-15｜AI 写 `assert True` 空壳测试或伪造 `test-report.md` 自宣通过
- **触发场景**：编码 Agent 跳过真实逻辑或手写一份虚假“全部通过”报告。
- **确定性防御**：双层无人质检——① 平台 `VerificationRunner` 脱离 AI 实跑构建/测试命令并签发 `evidence_sha256`，仅看真实退出码 `0` 与 JUnit XML；② 全新 `read-only` 会话 `Reviewer Agent` 审计 `git diff` 与测试断言实质性，空测直接打回。
- **回归用例**：伪造 `test-report.md` 但单测真实失败时，门禁 100% 拦截。

### P-16｜Playwright 截出未加载完的纯白屏/报错页假截图
- **触发场景**：SPA 页面还在 Loading、路由 404 或控制台抛出未捕获 JS 异常。
- **确定性防御**：等待健康检查与 `networkidle` + 关键 DOM 可见；监听 `pageerror` / HTTP ≥ 500 报错；对输出 PNG 计算图像像素方差，纯白/纯黑单色屏直接判截图失败不录入正式展示集。
- **回归用例**：模拟空白页与抛异常页面，验证被截图门禁拦截。

### P-17｜自动修复陷入死循环烧爆额度
- **触发场景**：同一编译错误或环境缺失连续修复无进展。
- **确定性防御**：每次失败计算标准化错误栈指纹 `error_fingerprint`；连续两次出现完全相同指纹或累计达 `max_retry_count`（默认 3 轮）立即熔断，保留 Worktree 现场并推送 `circuit_breaker` 到 `Action Inbox`。
- **回归用例**：构造不可修复的报错，验证最多执行 3 次（或重复指纹提前）精准熔断。

### P-18｜ChatGPT Plus/Pro 账号触发 `QUOTA_HIT` 限流丢进度
- **触发场景**：多项目运行中途触发 `429 / usage limit / rate limit`。
- **确定性防御**：识别后保留当前 Worktree 已有代码不清理，置 `blocked_quota`（不计失败、不扣 `retry_count`），读取官方 `account/rateLimits/read` 返回的 `resetsAt` 设定后台唤醒定时器，到期自动继续。
- **回归用例**：模拟 `QUOTA_HIT` 返回，验证 Worktree 保留、重试计数为 0、`wake_at` 被正确设置。

### P-19｜后端重启丢失待审批、SQLite 锁库或热重载卡死
- **触发场景**：运行中强杀后端、`uvicorn --reload` 被长 SSE 挂死、异步持锁导致 `database is locked`。
- **确定性防御**：严守短事务不跨 `await`；`action_inbox_items` 持久化落库；启动时执行磁盘 Worktree 与 SQLite 状态对账恢复；SSE 采用内存队列并在 `lifespan` 停机时 0.2s 广播关闭信号。
- **回归用例**：挂起审批后重启服务验证收件箱完整存在；有活跃 SSE 连接时关闭服务 1 秒内干净退出。

### P-20｜模板 `.zip` 路径穿越/炸弹攻击与交付包/推送敏感密钥泄露
- **触发场景**：上传恶意 `.zip` 模板包（含 `../../` 或超高压缩比），或项目代码误带 `.env` / `sk-` / 私钥。
- **确定性防御**：模板解压前逐条校验 `resolve().is_relative_to(staging_dir)`、限制总解压体积（默认 ≤ 200MB）与文件数（≤ 5,000），自动剔除 `.git/`、`node_modules/`、`.venv/`、`.env`；所有日志、导出 Zip 与 `git push` 统一经脱敏器与密钥正则/私钥头阻断扫描，严禁推向平台自身仓库。
- **回归用例**：上传含 `../evil.txt` 与 `.env` 的模板 Zip 验证拦截与清洗；含伪造 `sk-` 密钥的项目执行对客打包与推送被 100% 阻断。
