# macOS 测试与设计审查（2026-11-03）

对象：当前仓库提交 `9d3d3c6`。环境：Apple Silicon arm64、macOS 26.5、Python 3.14.6、内置 PostgreSQL 16.10。

结论：已测试的正常业务流程可以运行，但存在离线数据处理、备份可靠性及桌面适配缺陷。测试通过不能覆盖下面的异常场景。本轮未修改产品源码。

## 1. 已执行的验证

| 项目 | 结果 |
| --- | --- |
| `uv sync --frozen` | 成功 |
| `pytest tests/unit` | 232 passed |
| 独立 PostgreSQL 下运行全套 `pytest` | 386 passed，1 条 TestClient 弃用警告 |
| `ruff check app scripts tests` | 通过 |
| `pyright app` | 0 errors / 0 warnings |
| `python packaging/build.py` | 成功；资源合计约 85.5 MiB |
| `cargo check` / `cargo build --locked --offline` | 成功；macOS 下 diagnostics.rs 存在一个未使用 import 警告 |
| 现有 Playwright 测试，指定 WebKit | 12 passed，约 16 秒 |
| Rust 桌面可执行文件 `--smoke` | 通过，约 20.44 秒 |
| 中文及空格数据目录 | `/tmp/ls-macos-smoke-中文 空格-1103` 下自检通过 |

WebKit 测试覆盖登录、课程、会话检索、游标翻页、导入预览、复习评分、Text2SQL、只读权限、管理员观测、ZIP 下载和手机布局。

桌面自检覆盖资源定位、密钥生成、initdb、数据库启动、迁移、sidecar 启动、healthz、备份和数据库停止。使用新建临时数据库，未连接或改动用户已有学习数据库；测试网站及临时数据库已停止。

最初在数据库尚未准备好时的测试结果为 233 passed / 150 skipped / 3 failed / 3 teardown errors，失败源于数据库连接条件。准备隔离数据库后全部通过，不将初始失败计为产品 bug。

日志保存在 `data/verification/macos-audit/`（被 git 忽略）。

## 2. 问题，按优先级排列

### P1：离线同步把登录失效等可恢复错误当成永久失败，直接删除草稿

- 位置：`app/static/app.js:365`，特别是第 385–388、402–405 行。
- 行为：所有 4xx 响应都会递增 dropped，随后删除 IndexedDB 中对应的草稿或复习操作。
- 触发：离线期间会话过期，恢复联网后自动同步收到 401；CSRF 过期收到 403；或网关限流返回 429。
- 影响：尚未成功上传的笔记、复习操作不可再重试，用户只能看到“操作已失效”。
- 验证：直接提取当前源码中的 `flushOfflineWork`，在 Node 中注入 API 错误和 IndexedDB 删除记录桩。401、403、429 三种情况都调用了 `idbDelete("drafts", "draft-1")`。这是函数级故障注入验证，未声称完整浏览器断网场景已复现。
- 建议：401/403 保留数据并提示重新认证；429 按退避机制重试。只有明确确认资源永久不可用的错误才能进入可恢复的失败区，避免直接丢弃。

### P1：离线数据库未按账号隔离，退出登录不清除或锁定缓存

- 位置：`app/static/app.js:231`、`:320`；`app/static/offline.html:307`；`app/routers/auth.py:78`；`app/main.py:211`。
- 证据：所有账号共用 `ls-offline` 数据库，记录按会话 ID 保存；草稿和待同步操作没有所属账号校验；logout 只清理 session；`/offline` 无登录依赖，直接提供读取该数据库的页面。
- 影响：同一浏览器或桌面 WebView 切换账号后存在前一账号离线资料暴露风险；旧账号草稿可能按新账号身份提交，若新账号无权访问则又触发上一项的数据丢弃。
- 验证级别：源码审查。额外浏览器复现请求两次遭自动审批审查超时阻止，没有执行，不将其标记为界面实测。
- 建议：按稳定用户标识隔离数据库或记录；同步前检查操作属主与当前用户一致；退出时提供明确的清除/锁定策略。仅给 `/offline` 加服务器鉴权不足以保护已经缓存到本机的数据。

### P1：失败的备份文件会阻止当天再次自动备份

- 位置：`app/desktop.py:214`、`:247`。
- 行为：直接将 pg_dump 输出写入最终 `.dump` 文件；失败时只抛异常，不移除残缺文件。`backup_due()` 只看文件修改日期，不检查备份是否成功。
- 验证：在临时目录注入“写入部分 dump 后返回非零”的 pg_dump 故障，得到残缺文件仍存在、`backup_due(...) == False`。
- 影响：磁盘写满或备份进程中断后，当天后续启动可能跳过备份；保留份数的计算也会将残缺文件当成有效备份。
- 建议：先写 `.partial`，成功并做基本校验后原子重命名；失败清理临时文件；仅完整备份参与日期和保留份数判断。
- 相关设计限制：自动备份逻辑位于 bootstrap，缺少常驻运行期间的定时备份。桌面长期收进托盘运行时，备份不会按天自动更新。

### P2：macOS 自定义标题栏缺少 Tauri 拖拽权限

- 位置：`desktop/src-tauri/capabilities/default.json:6`、`app/templates/partials/desktop_frame.html:11`、`desktop/src-tauri/src/lib.rs:81`。
- 证据：页面使用 `data-tauri-drag-region`，但能力只声明 `core:default`。本次下载的 Tauri 2.12.5 默认 window 权限不包含 `allow-start-dragging`，拖拽脚本会调用该命令。此外，主窗口导航到 `http://127.0.0.1:<port>`，当前能力没有配置 remote URL。
- 影响：自定义顶部拖拽区的 IPC 权限不完整；不能因为 HTML 中存在属性就认为 macOS 拖拽可用。
- 验证级别：配置与实际锁定依赖源码核对，未进行原生窗口鼠标拖拽实测。不能据此声称系统原生标题栏所有区域均无法拖动。
- 建议：为主窗口配置严格限定的本机来源及最小拖拽权限，避免通配所有远程地址；增加 WKWebView 原生窗口拖拽验收。

### P2：项目命令名 `ls` 覆盖 macOS 系统命令

- 位置：`pyproject.toml:34`。
- 验证：依赖安装后执行 `.venv/bin/ls -la` 返回项目 CLI 用法错误，退出码 2，而非目录列表。
- 影响：激活虚拟环境或使用 `uv run` 后，常用 `ls` 和依赖它的脚本可能执行到本项目。PostgreSQL 构建脚本虽然已重排 PATH 规避，其他调用方仍受影响。
- 建议：改用 `learning-space` 或 `ls-cli` 等不与系统命令冲突的名称，并更新使用文档。

### P2：桌面文档宣称的端口环境变量未被 Rust 配置读取

- 位置：`desktop/src-tauri/src/config.rs:71`；`desktop/src-tauri/src/server.rs` 的 `command()`；`desktop/README.md` 的环境变量表。
- 证据：首次创建 config.json 时始终从 8765 / 55432 扫描；没有读取 `LS_PORT` / `LS_PG_PORT`。随后 Rust 又将选定端口作为参数和环境变量传入 sidecar，覆盖外部设置。
- 影响：按文档指定自定义端口启动桌面壳不会按预期生效。单独运行 Python sidecar 的环境变量行为与桌面壳不一致。
- 验证级别：源码审查。
- 建议：Rust 首次生成配置时读取并校验环境变量，补充“指定端口被占用”的行为测试；或删除不支持的文档承诺。

## 3. 验证边界及建议

- 本轮没有生成并安装 DMG，未验证 Gatekeeper、公证、安装后重定位及最低支持版本 macOS 13。资源构建和开发可执行文件 smoke 通过，不等于最终安装包验证通过。
- WebKit 自动化不是原生 Tauri WKWebView 完整验收；托盘、全局快捷键、Dock 重开、窗口拖拽和退出竞态仍需原生 UI 验证。
- 没有对真实手机、防火墙、多网卡和睡眠恢复进行测试。
- 建议先修复三项 P1，再处理桌面权限和 CLI 命名；新增测试应覆盖失败备份、401/403/429 同步、账号切换和真正的窗口交互。

本次正常流程的自动测试总体可靠，但现有桌面外观测试主要通过字符串断言检查模板、CSS 和配置；它们不能证明运行时权限及交互正确。
