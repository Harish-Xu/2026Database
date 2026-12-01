# macOS 真机验收报告（2026-12-01）

对象：Learning Space `0.4.1`，仓库 `main` 分支提交 `c2d261b`，加上本轮尚未提交的修复。

环境：MacBook Pro（Apple Silicon arm64）、macOS 26.5（25F71）、3024 × 1964 Retina；Python 3.14.6、Node 24.4.1、Rust 1.98.1、Playwright WebKit 27.2。数据层为本轮从源码重建的 PostgreSQL 16.10 + pgvector 0.8.0 + pgcrypto，另用官方 `v0.4.1` DMG 做了对照。

结论：源码门禁、WebKit 页面测试、桌面壳、局域网访问和本地重打的 DMG 均通过。官方 `v0.4.1` DMG 在本机无法完成 `initdb`，根因是随包的 OpenSSL dylib 签名失效，macOS 26 以 `SIGKILL (Code Signature Invalid)` 终止进程；本轮已修复打包链，并用重打的 DMG 验证首启、建号、拖拽、托盘、Dock 重开、退出清理和手机访问开关。真实手机与 Intel Mac 未测，见“边界与已知风险”。

## 1. 结果总览

| 层面 | 项目 | 结果 |
| --- | --- | --- |
| 依赖与静态检查 | `uv sync --frozen`、`uv lock --check` | 通过；editable 元数据由 0.3.0 更新为 0.4.1 |
| 静态检查 | `ruff check .` | All checks passed |
| 静态检查 | `pyright app` | 0 errors / 0 warnings |
| 后端测试 | `pytest` | 426 passed，1 条 Starlette/httpx 弃用警告，25.05 s |
| 端到端验收 | `scripts/verify.py` | 43/43 PASS，0 FAIL，542 ms |
| 检索评测 | `scripts/evaluate_retrieval.py` | 词法 16/16，Recall@10 100%，MRR 1.000；无 `EMBEDDING_API_KEY`，混合路径按设计跳过 |
| Text2SQL 评测 | `scripts/eval_text2sql.py --provider mock` | 17/30（56.7%），合法率 100%，越权拦截 12/12 |
| 页面 E2E | Playwright WebKit | 13 passed（含新增离线 401 用例），12.3 s |
| 桌面资源 | `packaging/build.py` | pgsql 29.8 MiB + sidecar 69.0 MiB + sql 0.1 MiB，合计 99.0 MiB |
| 桌面壳 | Rust `cargo check` / `tauri build` | 通过，0 warning |
| 安装包 | 本地重打 DMG | 55 MiB，`hdiutil verify` 通过，SHA-256 `85629b16…212fc2` |
| 桌面自检 | `--smoke` | 最终安装包 2.36 s；中文 + 空格 `LS_HOME` 2.58 s |
| 原生交互 | 首启建号、拖拽、托盘、Dock 重开、退出 | 通过 |
| 局域网 | 开关、局域网地址登录、PG 端口隔离 | 通过 |
| 真实手机 | 扫码访问与手机端操作 | 未测，需要第二台设备 |

## 2. 源码与自动化测试

测试库和演示库都建在本轮临时 PostgreSQL 16.10 实例上，端口 5433；`init_db.py --reset` 建出 20 张表、18 个视图、14 个迁移，`seed_demo.py` 写入 5 门课、30 个会话、420 条消息。

- `pytest` 使用 `learning_space_test`。第一次以 `--auth=trust` 启动测试实例时，`test_bootstrap_overrides_role_passwords` 因为“任意密码都能登录”失败；改用 `scram-sha-256` 后 426 项全部通过。这次失败来自测试环境的认证配置，不计为产品缺陷。
- `scripts/verify.py` 在干净播种的演示库上 43/43。Playwright 会留下导入预览批次和来源记录，之后再跑验收会出现 2 项计数不符；重新 `init_db.py --reset` + `seed_demo.py` 后恢复。这是已知的测试数据污染，不影响应用逻辑。
- 检索评测的混合路径需要 `EMBEDDING_API_KEY`，本轮没有配置，因此只记录词法基线。词法结果与仓库基线一致。
- Text2SQL 结果与仓库记录一致：执行准确率 17/30，合法率 100%，12 条越权用例全部拦截。

本轮新增 3 个备份单元测试和 1 个离线同步 E2E，因此 pytest 从 423 增至 426，Playwright 从 12 增至 13。

## 3. 安装包与签名

官方 `v0.4.1` DMG 的文件名、大小和 SHA-256 与 Release 中的 `SHA256SUMS.txt` 一致（`893cc882…f30630f`，58,653,255 字节）。挂载后：

- `hdiutil verify` 通过，`codesign --verify --deep --strict` 通过。
- `spctl -a -t exec` 返回 `rejected`，因为包是 ad-hoc 签名、未公证。带 quarantine 启动时出现“Apple 无法验证 Learning Space”的系统提示；按 README 执行 `xattr -dr com.apple.quarantine` 后可启动。
- 从 DMG 挂载点执行 `--smoke`，在 `initdb` 步骤失败，退出码 `-1`，没有 stderr；把 app 复制到 `/tmp` 后同样失败。单独执行包内 `initdb --version` 返回 137（SIGKILL）。崩溃报告显示：
  - `termination: code 2 namespace CODESIGNING indicator Invalid Page`
  - `exception: EXC_BAD_ACCESS / SIGKILL (Code Signature Invalid)`
- `codesign --verify --strict` 对 `pgsql/lib/libssl.3.dylib`、`libcrypto.3.dylib` 报 `invalid signature (code or signature have been modified)`。只重签这两个文件后，同一份官方 app 的 `--smoke` 4.11 s 通过。

本地修复后重新构建的资源为 99.0 MiB，app bundle 111.18 MiB，DMG 55 MiB。最终 DMG 的 SHA-256 为 `85629b16…212fc2`，`hdiutil verify` 通过；安装后 `codesign --verify --deep --strict` 通过，sidecar `--version` 为 0.4.1，`--smoke` 2.36 s 通过。

## 4. 桌面壳真机检查

用独立的 `LS_HOME` 启动安装后的 app，避免改动已有数据目录。

| 检查 | 结果 |
| --- | --- |
| 首次启动 | `/healthz` 返回 `desktop:true`、`initialized:false`，窗口进入 `/setup` |
| 建号 | 通过原生 WKWebView 输入 `macadmin` / Mac Tester / `MacTest123!`，提交后 `initialized:true`，进入“学习概览” |
| macOS 拖拽区 | 拖动顶部 30px 后窗口位置从 `116,46` 变为 `0,56`，拖拽生效 |
| 托盘菜单 | 左键点击状态栏图标，菜单显示“打开学习空间 / 手机访问… / 打开粘贴导入 / 重新启动本地服务 / 打开日志目录 / 退出” |
| 托盘退出 | 点“退出”后 sidecar、PostgreSQL、桌面进程全部结束，8765 端口关闭 |
| 关闭窗口 | `Cmd+W` 隐藏窗口，进程和 `/healthz` 保持运行 |
| Dock 重开 | 窗口隐藏后点 Dock/`open`，主窗口重新出现（窗口数 0 → 1） |
| 全局快捷键 | `Ctrl+Shift+Space` 可重新显示窗口 |
| 升级/重复构建 | 连续执行 `tauri build` 不再出现资源复制 `Permission denied` |

截图、构建日志和自检 JSON 保存在 `data/verification/macos-2026-12-01/`（该目录被 git 忽略）。

## 5. 局域网访问

在同一台 Mac 上通过本机 Wi-Fi 地址 `10.47.232.46` 验证，未使用第二台设备。

- 打开“允许同一 Wi-Fi 下的手机访问”后，`config.json` 的 `lan_enabled` 变为 `true`，`/healthz` 的 `bind_host` 为 `0.0.0.0`。
- `10.47.232.46:8765/login` 返回 200；用 `macadmin` 提交登录返回 303 并跳到 `/dashboard`，页面返回 200。
- `ls-server` 监听 `*:8765`；PostgreSQL 仍只监听 `127.0.0.1:55432`，从 `10.47.232.46:55432` 连接被拒绝。
- 关闭开关后监听恢复 `127.0.0.1`，局域网地址 3 秒超时。

真实手机扫码、手机浏览器布局、访客网络/AP 隔离和休眠唤醒未测。

## 6. 发现的问题

| 编号 | 优先级 | 问题 | 状态 |
| --- | --- | --- | --- |
| F1 | P0 | 官方 0.4.1 DMG 在 macOS 26.5 上 `initdb` 被系统杀死，应用无法启动 | 已修复，本地重打验证 |
| F2 | P1 | 第二次执行 `tauri build` 时资源复制报 `Permission denied` | 已修复 |
| F3 | P1 | 备份失败会留下残缺 `.dump`，并阻止当天再次自动备份 | 已修复，新增测试 |
| F4 | P1 | 离线同步把 401/403/429 当永久失败，删除未上传草稿 | 已修复，新增 E2E |
| F5 | P2 | macOS 顶部拖拽区、托盘左键、Dock 重开不工作 | 已修复，原生实测 |
| F6 | P3 | `diagnostics.rs` 在 macOS 上产生未使用 import 警告 | 已修复 |

## 7. 边界与已知风险

1. **离线缓存没有按账号隔离（未修复，按你的选择记录）**：所有账号共用 `ls-offline` IndexedDB，草稿和待同步操作没有属主字段，`/offline` 也不要求登录。同一浏览器切换账号时，后一个账号可能看到前一个账号缓存的会话和草稿；旧草稿也可能按新账号身份提交。当前规避方式是换账号前点“清除本机离线数据”，或使用不同的浏览器配置文件/系统账号。彻底修复需要按用户拆分库、给记录加 owner 校验，并让 `/offline` 走登录态或本地解锁。
2. **`ls` 命令覆盖系统命令（未修复）**：依赖安装后 `.venv/bin/ls` 是这个项目的 CLI；本轮启动测试时再次遇到 `ls -la` 被解释成 CLI 参数。建议把 console script 改名为 `learning-space`，保留一段时间的 `ls` 兼容别名并更新文档。
3. **`LS_PORT` / `LS_PG_PORT` 文档与实现不一致（未修复）**：`desktop/README.md` 说首次生成配置时可覆盖端口，Rust `config.rs` 目前只从 8765/55432 起扫描，没有读取这两个变量。应二选一：实现环境变量覆盖，或删掉这条文档承诺。
4. **Gatekeeper 与公证**：当前是 ad-hoc 签名，`spctl` 拒绝，用户需要右键“打开”或移除 quarantine。课程演示可接受，正式分发需要 Apple Developer 证书与公证。
5. **真实手机、Intel Mac、macOS 13、干净用户机未覆盖**：桌面自检和局域网测试都在本机完成；防火墙提示、AP 隔离、锁屏/休眠恢复、外接显示器下的窗口位置仍需人工验收。
6. **E2E 会污染演示库**：Playwright 创建导入预览批次和来源记录，跑完验收前需要重新播种；建议 CI 保持“先 verify 后 E2E”的顺序，或在 E2E 后清理。

## 8. 复现命令

```bash
uv sync --frozen
.venv/bin/python -m ruff check .
.venv/bin/python -m pyright app
.venv/bin/python -m pytest
.venv/bin/python scripts/verify.py
.venv/bin/python scripts/evaluate_retrieval.py --user alice --k 10
.venv/bin/python scripts/eval_text2sql.py --provider mock

# 打包（先安装构建工具）
uv pip install -r packaging/requirements.txt
.venv/bin/python packaging/build.py --force-fetch --clean-sidecar
cd desktop && npx tauri build --bundles app --target aarch64-apple-darwin
APP="src-tauri/target/aarch64-apple-darwin/release/bundle/macos/Learning Space.app"
codesign --force --deep --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"

# 桌面自检
LS_HOME="$TMP/ls-smoke" "$APP/Contents/MacOS/learning-space-desktop" --smoke
```

上一轮 macOS 审查见 [macos-audit-2026-11-03.md](macos-audit-2026-11-03.md)。

## 9. 修复记录

### F1：macOS 26 上官方 DMG 无法启动（P0）

**现象**：官方 `v0.4.1` DMG 挂载或复制到 `/tmp` 后运行 `--smoke`，在 `initdb` 失败；直接运行包内 `initdb --version` 返回 137。崩溃报告为 `CODESIGNING / Invalid Page`，不是 PostgreSQL 参数或路径问题。

**根因**：`install_name_tool` 重写 Homebrew `libssl.3.dylib`、`libcrypto.3.dylib` 的 install name 后，原签名失效。macOS 15 的 CI 能容忍这种残留签名，macOS 26 会在加载时直接杀掉进程。之前的 CI 只用 `codesign --deep` 签 `.app`，没有覆盖 `Contents/Resources/resources/pgsql/lib` 下的松散 dylib。

**修复**：

- `packaging/build.py` 新增 `sign_macos()`：在 `relocate_macos()` 之后遍历 PostgreSQL 目录中的 Mach-O 文件，逐个 `codesign --force --sign - --timestamp=none`，并用 `codesign --verify --strict` 校验；任何失败直接中止构建。
- `.github/workflows/desktop.yml` 在 app 构建后再次显式签 `pgsql` 资源，再对 `.app` 做 deep 签名和严格校验。
- `desktop/README.md`、`docs/desktop-packaging.md` 更新 macOS 构建与签名步骤。

**验证**：只重签官方包里两个 OpenSSL dylib，原 app 的 `--smoke` 即从失败变为 4.11 s 通过；本地完整重建后，最终 DMG 安装、`codesign --verify --deep --strict`、`--smoke` 2.36 s、中文 + 空格路径 `--smoke` 2.58 s 均通过。

### F2：重复构建报 `Permission denied`（P1）

**现象**：第一次 `tauri build` 成功后，第二次构建在复制资源时失败，错误为 `Permission denied (os error 13)`；资源目录里的 `libssl.3.dylib`、`libcrypto.3.dylib` 权限是 `444`。

**根因**：`packaging/postgres/build_macos.sh` 用 `cp -L` 复制 Homebrew dylib，保留了只读权限；Tauri 第二次构建复制资源时需要覆盖同名文件，open-for-write 被拒绝。

**修复**：复制后执行 `chmod u+w`，恢复属主可写。文件：`packaging/postgres/build_macos.sh`。

**验证**：清理并连续重建 app 两次均成功；最终 DMG 再次安装、签名校验和 `--smoke` 通过。

### F3：备份失败留下残缺文件（P1）

**现象**：向 `run_backup` 注入“写入部分内容后退出 1”的 `pg_dump`，备份目录仍留下 `learning-space-*.dump`，`backup_due()` 返回 `False`，当天后续启动会跳过自动备份。

**修复**：`app/desktop.py:run_backup` 改为先写 `*.dump.partial`；`pg_dump` 失败、无法执行或输出为空时删除临时文件；成功后检查非空，再用 `os.replace` 原子改名为最终 `.dump`。保留份数只统计最终文件。

**验证**：新增 `tests/unit/test_backup.py` 三项用例（失败清理、空文件拒绝、成功改名）；再次注入失败后目录为空、`backup_due()` 为 `True`；pytest 426 项通过。

### F4：离线同步丢弃可恢复的草稿（P1）

**现象**：`flushOfflineWork` 对所有 4xx 都递增 `dropped` 并删除 IndexedDB 记录。会话过期收到 401、CSRF 过期收到 403、网关限流收到 429 时，未上传的批注和复习操作会直接消失。

**修复**：`app/static/app.js` 增加 `offlineStatusIsRetryable`。401/403/408/425/429、5xx 和网络错误保留记录并停止本轮同步；401/403 提示重新登录，429 提示稍后重试；只有 400/404/422 等明确不可恢复的响应才删除。新增 E2E `tests/e2e/app.spec.mjs`：拦截 `/api/annotations` 返回 401，确认草稿仍在；改为 200 后确认删除。

**验证**：Playwright WebKit 13/13 通过，新增用例耗时约 0.7 s。

### F5：macOS 拖拽、托盘和 Dock 重开（P2）

**现象**：顶部 30px 拖拽区不能移动窗口；托盘图标左键没有菜单；关闭窗口后点 Dock 图标不恢复窗口。

**根因与修复**：

- 拖拽：页面加载的是 `http://127.0.0.1:<port>`，属于远程来源，默认 capability 只覆盖本地 URL。为 `main` 窗口增加 `main-remote` capability，匹配 `http://127.0.0.1:*` 与 `http://localhost:*`，并加入 `core:window:allow-start-dragging`；默认 capability 也补上该权限。
- 托盘：`TrayIconBuilder` 设了 `show_menu_on_left_click(false)`，但没有实现左键显示窗口，导致左键无响应。移除该设置，左键直接打开菜单。
- Dock：补 `RunEvent::Reopen`，在没有可见窗口时显示并聚焦主窗口。

**验证**：安装后的 app 拖拽从 `116,46` 移到 `0,56`；左键托盘列出 6 个菜单项，点“退出”后 sidecar/PostgreSQL/桌面进程全部停止；`Cmd+W` 隐藏后 `open` 恢复窗口（0 → 1）。

### F6：macOS 编译警告（P3）

`desktop/src-tauri/src/diagnostics.rs` 的 `std::process::Command` 只在 Windows 分支使用，macOS 编译时出现 unused import。改为 `#[cfg(windows)]` 引入。最终 `tauri build` 无警告。
