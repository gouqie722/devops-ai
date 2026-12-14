# PROGRESS.md — 实际开发进度

只记录实际发生的工作和测试结果。任务编号见 `DEVELOPMENT_PLAN.md`。

## 当前阶段

- Phase 1 — 工程初始化：**已完成**（Docker 与真实 GitLab 验证受环境阻塞，见下）。
- Phase 2 — 项目与迭代：**代码已实现**。真实 MySQL 迁移与 GitLab/SSH 联调待验证。
- Phase 3 — CI/CD 最小闭环已实现，测试 MySQL 已迁移。真实 GitLab、Docker、SSH 的端到端验证待环境具备后执行。

## 开发环境（实测）

| 工具 | 结果 |
|---|---|
| Python | 3.15.0（Windows 原生） |
| uv | 未预装；`python -m pip install --user uv` 安装 0.13.13，以 `python -m uv` 调用 |
| Node.js / npm | v22.22.1 / 10.9.4（PowerShell 执行策略禁止 `npm.ps1`，使用 `npm.cmd`） |
| Git | 2.46.0 |
| Docker / WSL2 | **未安装** |
| MySQL | 公司测试环境 MySQL（开发与 pytest 共用，见下文「数据库切换为 MySQL」）；Phase 1 初期使用的便携 PostgreSQL 17.12 已停止，文件保留在 `.devtools/` 由用户决定是否删除 |
| Redis | 便携版 5.0.14.1（tporadowski/redis），`.devtools/`，127.0.0.1:6379 |

SPEC 约定的 Windows + WSL2 + Docker 开发环境不具备。

## Phase 1 结果

### 文件变更

| 路径 | 内容 |
|---|---|
| `AGENTS.md`、`DEVELOPMENT_PLAN.md`、`PROGRESS.md`、`README.md` | 工程约束、任务拆分、进度、启动说明 |
| `docs/API.md`、`docs/ARCHITECTURE.md`、`docs/DATABASE.md`、`docs/DEPLOYMENT.md` | Phase 1 接口契约、架构、表结构、部署说明 |
| `.gitignore`、`.gitattributes`、`.env.example`、`docker-compose.yml` | 根配置；Compose：postgres、redis、migrate、api、frontend |
| `backend/` | FastAPI 工程、`pyproject.toml`、`uv.lock`、Alembic 迁移 `0001_phase1_initial`、`Dockerfile`、测试 |
| `frontend/` | Vite + React 工程、`package-lock.json`、`Dockerfile`、`nginx/default.conf`、测试 |
| `scripts/dev-services.ps1` | 本地便携 PostgreSQL/Redis 启停 |

### 已完成功能

- **工程**：Monorepo；后端 uv + 锁文件；前端 npm + 锁文件；Docker Compose 与两个 Dockerfile。
- **配置**：启动时校验必填项与格式（密钥长度、加密密钥 32 字节、GitLab 地址 https），报错不输出值。
- **数据库**：SQLAlchemy 2 async + asyncpg；Alembic async 迁移，表 `users`、`projects`（Phase 1 最小列）、`project_members`、`gitlab_settings`（单例 CHECK id=1）、`audit_logs`。
- **健康检查**：`/api/v1/health/live`、`/api/v1/health`（PostgreSQL + Redis，失败 503 degraded）。
- **认证**：Argon2id；HttpOnly 会话 Cookie（HS256 签名令牌）；CSRF 双提交且绑定令牌声明；每请求重新加载用户，禁用即失效；登录失败统一 401。
- **RBAC 与项目授权边界**：ADMIN/DEVELOPER/VIEWER；`require_role`；`require_project_access`（ADMIN 全部项目，其他角色仅成员项目）。本阶段无项目 API，仅服务层测试。
- **用户管理**：`/users` 列表、创建、更新；`USERNAME_EXISTS`、`CANNOT_MODIFY_SELF`、`LAST_ADMIN`（行锁防并发）。
- **单一 GitLab PAT**：`/settings/gitlab` GET/PUT/DELETE、`/settings/gitlab/test`；AES-256-GCM 加密（AAD 绑定用途）；脱敏 `****` + 末 4 位；连接测试调用 `/api/v4/user`，不跟随重定向、校验 TLS，区分 INVALID_TOKEN / INSUFFICIENT_PERMISSION / NETWORK_ERROR / TIMEOUT / TLS_ERROR / UNEXPECTED_RESPONSE。
- **审计**：登录成功/失败、用户创建/更新、PAT 更新/清除/测试；不含秘密。
- **统一错误与 trace_id**：`{code,message,trace_id}`，`X-Trace-Id` 响应头，422 不回显输入，500 不泄露细节。
- **管理员初始化**：`python -m app.cli create-admin --username <name> [--password-stdin]`，无默认密码。
- **前端**：登录页、主布局（左侧导航、顶部用户与退出）、路由守卫、403/404；工作台（真实健康状态）；系统设置 → GitLab PAT（Token 仅存组件本地状态）、用户管理。API 客户端自动带 CSRF 头、401 跳登录。

### 测试命令与结果

均为实际执行结果（最终一轮由编排者在合并后复跑）。

| 位置 | 命令 | 结果 |
|---|---|---|
| backend | `python -m uv run ruff check .` | All checks passed |
| backend | `python -m uv run ruff format --check .` | 54 files already formatted |
| backend | `python -m uv run mypy app`（strict） | no issues found in 40 source files |
| backend | `python -m uv run pytest -q -rs` | **79 passed, 0 skipped**（真实 PostgreSQL `devops_test` + 真实 Redis db 15） |
| frontend | `npm.cmd run lint` | 0 错误 0 警告 |
| frontend | `npm.cmd run typecheck` | 通过 |
| frontend | `npm.cmd run test` | 6 个文件，**32/32 passed** |
| frontend | `npm.cmd run build` | 通过 |

后端测试覆盖：配置校验、加解密（篡改/错误 AAD/错误密钥）、密码哈希、JWT 过期与伪造、登录与 Cookie 属性、CSRF、禁用用户、RBAC、用户管理规则、GitLab 设置与连接测试（respx 模拟 200/401/403/500/非 JSON/超时/连接错误/TLS/302 不跟随）、响应与审计无 PAT 明文、项目授权、健康检查（Redis 不可用 503）、trace_id、Alembic `downgrade base`→`upgrade head` 往返与 `alembic check`、CLI 子进程。

### 实际运行验证

1. 开发库 `devops` 执行 `alembic upgrade head` 成功，当前版本 `0001_phase1_initial (head)`。
2. CLI 创建管理员 `admin` 成功；重复用户名退出码 1。
3. 前后端联调：启动 uvicorn（127.0.0.1:8000）与 Vite dev server（127.0.0.1:5173），通过 Vite 代理发真实 HTTP 请求（脚本 `.devtools/integration_smoke.py`，未入库），**24/24 项通过**：
   - 前端首页与 SPA 回退 200；经代理 `/health` 200（database ok、redis ok），`X-Trace-Id` 透传；
   - 匿名 `/auth/me` 401；错误密码 401；登录 200，`devops_session` HttpOnly、`devops_csrf` 非 HttpOnly；
   - 无 CSRF 头写请求 403 `CSRF_FAILED`；保存假 PAT 返回 `****wxyz`，PUT/GET 响应无明文；
   - 测试连接（占位地址 gitlab.example.com）返回 `success=false, NETWORK_ERROR`；
   - 用户列表、创建 VIEWER 201；清除 PAT 204，之后 `configured=false`；登出 204 后 `/auth/me` 401；
   - VIEWER 登录后访问 `/settings/gitlab`、`/users` 均 403。
4. 检查 uvicorn 与 Vite 日志：假 PAT、管理员密码、VIEWER 密码均未出现。
5. 验证结束后已关闭 uvicorn 与 Vite；PostgreSQL、Redis 仍在运行（`scripts/dev-services.ps1 stop` 可停止）。

### 未验证项

- **真实 GitLab 集成未验证**：只连过占位地址；200/401/403/超时/TLS/重定向仅用 respx 替身验证。真实证书错误能否识别为 `TLS_ERROR` 未在真实环境确认。
- **Docker 未验证**：`backend/Dockerfile`、`frontend/Dockerfile` 的构建，`docker compose up`，Nginx 配置（`nginx -t`）均未执行；`python:3.15-slim` 与 `ghcr.io/astral-sh/uv:0.13.13` 镜像标签是否可拉取未确认。
- Linux 生产环境、production 模式下的 `Secure` Cookie、反向代理后的 `--proxy-headers` 未验证。
- 前端未在真实浏览器中人工检查（组件测试在 jsdom 中运行，联调为 HTTP 层验证）。

### 遗留问题

1. **Redis 版本**：本地便携 Redis 为 5.0.14，不支持 SPEC §12 需要的 `XAUTOCLAIM`（≥ 6.2）。Phase 3 前需要 Docker/WSL2 或更新的 Redis 构建。
2. **会话令牌无服务端吊销**：退出只清 Cookie；令牌在有效期内被窃取仍可用（禁用用户立即失效）。如需吊销需增加会话表。
3. **前端 lock 文件 registry**：`package-lock.json` 的 `resolved` 指向本机 npm 镜像 `registry.npmmirror.com`；构建环境不能访问时需调整 registry 后重新生成。
4. **ruff/mypy 目标版本**设为 py3.14（工具对 3.15 的识别未验证），运行时为 3.15。
5. **PAT 清除前的在途任务检查**：任务表在 Phase 3 引入，届时补充；当前未伪造该检查。
6. 前端 antd chunk 约 893 kB（gzip 280 kB），后续页面增多时可按路由懒加载。
7. 本工具环境下 PowerShell 输出显示不稳定，验证命令通过 `.cmd` 脚本运行并将输出写入文件读取。

## Phase 2 — 项目与迭代（2026-12-12）

### 交付

- P2-01 ～ P2-04、P2-06 扩展统一 GitLab REST 客户端，完成仓库 URL 规范化、唯一导入、分支保护与 Fast-forward 检查、构建模板识别、配置和成员管理。管理员可确认生产基线、初始化缺失分支及配置 Webhook。
- P2-05 对 SSH 私钥和口令按服务器及字段加密，连接测试验证已配置的 SHA256 主机指纹。环境配置校验部署目录、端口、服务及健康检查地址。
- P2-07 ～ P2-09 支持创建 NORMAL/FIX 迭代，约束六种状态和项目内版本唯一。MySQL 项目行锁与复合外键约束发布通道归属。Webhook 支持认证、筛选、去重及持久化。`reconcile-mrs` 命令用于核验合并请求及补偿查询。
- P2-10 新增项目列表与导入、项目详情与基础配置、迭代创建和启用、成员与环境配置、服务器管理入口。
- 修改范围包括 `backend/app` 的模型、Schema、服务、API、集成与 CLI，`backend/alembic` 的 Phase 2 迁移和共用库防护，`backend/tests` 的回归测试，`pyproject.toml` 与 `uv.lock` 的 AsyncSSH 依赖，`frontend/src` 的 API 类型、路由、页面和测试，以及 `docs` 的接口、迁移与联调说明。

### 外部环境与阻塞

- 根目录新建 Git 忽略的 `.env`。开发与 pytest 的数据库地址、Redis 均配置为用户指定的测试环境。生成独立的会话和加密密钥。GitLab 和回调地址留待真实联调配置。
- Redis 使用 `.env` 连接，认证并执行 `PING` 成功。
- MySQL 首次连接时账号能认证，但选择 `devops_ai` 库返回 1044。
- 按用户要求重试后，项目的 Python 3.15 和 asyncmy 使用 `.env` 成功进入 `devops_ai`。只读查询确认 MySQL 版本为 8.4.13，`SELECT 1` 成功。未发现与 Phase 1 或 Phase 2 同名的平台表，也未发现 `devops_ai_alembic_version`。实际迁移和数据库集成测试仍待执行。
- 创建首个管理员前再次只读检查，确认测试库已处于 `0002_phase2_projects`。通过项目 CLI 创建 `admin`，并复核该账号角色为 `ADMIN`、状态为启用且密码字段为 Argon2id 哈希。
- 首次验证时，自动审批拒绝了会清空、重建共享测试库平台表的 pytest 调用，理由是无法确认表归属及数据可清空。跑全量测试前仍需确认可清空平台测试表。
- 真实 GitLab、真实 SSH、Docker 和 LLM 集成均未验证。GitLab 核验等待用户搭建测试实例，真实 SSH 核验等待测试服务器。Phase 3 接续 Worker、Outbox 及构建部署流水线。

### 实际检查

- Python 3.15.2，`uv run ruff check .`、`uv run ruff format --check .`、`uv run mypy app` 通过。
- `SKIP_DATABASE_TESTS=1` 执行 `uv run --locked pytest -q -rs`，39 通过，53 跳过。测试覆盖仓库实例匹配、保护规则和快进检查、GitLab 错误及重定向、Webhook 校验和字段筛选。依赖真实 MySQL 的发布通道并发与 Webhook 去重持久化仍待运行。
- Alembic 离线生成升级 SQL，以及 Phase 2 回退到 Phase 1 的 SQL，均通过。
- 应用从 `.env` 加载配置并生成 OpenAPI，核对项目、初始化、迭代、启用、Webhook 和服务器路由成功。
- 使用临时回环 SSH 服务和随机密钥验证正确指纹可认证、错误指纹被拒绝。
- 使用 Node.js 22.24.0 执行 `npm.cmd run lint`、`npm.cmd run typecheck`、`npm.cmd run build`，均通过。Vitest 首轮的会话过期跳转测试超过默认查询等待时间，调整该测试的等待窗口后以 `npm.cmd run test -- --maxWorkers=1` 重跑，6 个测试文件共 33 项通过。

### 后端启动入口

- 在仓库根目录新增 `Makefile` 并补充 `README.md`。默认目标 `dev` 使用项目虚拟环境启动 Uvicorn 并启用热重载。`migrate` 和 `admin` 分别提供数据库迁移和交互式管理员创建命令。
- 用便携 GNU Make 4.4.1 验证三个目标的命令展开，在临时回环端口执行 `make dev PORT=0` 后，`/api/v1/health/live` 返回 200。管理员命令的帮助输出和 Alembic 离线 SQL 生成也已检查。

## Phase 3 — CI/CD 最小闭环

- DEV 部署通过 MySQL 任务、Outbox 和 Redis Streams 执行。Worker 支持租约、回收、有限重试、取消及远端状态核验。
- 项目页可手动部署当前已核验的 DEV HEAD。Webhook 核验提交所属 MR 后，可按提交信息中独立一行的 `[deploy dev]` 自动触发。合并事件和 Push 补查使用同一去重路径。
- Worker 通过 Git 检出、Docker 构建和校验归档生成产物，并经 SFTP 上传、校验和原子切换。构建、部署和恢复输出写入 Worker 终端及任务日志，由 SSE 支持实时查看和按位置重连。
- 管理员可通过平台调用 GitLab API 创建群组、子群组及仓库。仓库创建成功后尝试导入，导入失败时可使用返回的地址重试。GitLab 原生 CI/CD 由用户停用，平台部署前只读核对状态。
- 修复了 D 盘迁移后失效的后端虚拟环境启动器。开发配置包含用户给出的 GitLab 实例地址和本机任务文件目录。
- 测试 MySQL 已从 `0002_phase2_projects` 升级到 `0003_phase3_cicd`。Alembic schema 检查及离线升降级 SQL 生成通过。Redis 8.12.2 已实测 XADD、XREADGROUP、XAUTOCLAIM 和 XACK。
- 后端 Ruff、mypy、ASGI 路由冒烟检查通过，pytest 50 项通过，53 项依赖数据库清表的用例按配置跳过。前端 lint、类型检查、构建通过，Vitest 33 项通过。
- GitLab HTTP 已响应，HTTPS 探测超时。实际 PAT API 调用、对真实 GitLab 的新建操作和 Webhook 回调未验证。当前环境无 Docker CLI，真实构建与 SSH 部署待部署环境及可达的回调地址具备后验证。

## 待确认事项

（暂无）

## 2026-12-10 — MySQL / Redis 连接专项验证

- 按用户要求，使用后端现有环境和 `load_settings()` 加载的配置执行只读连接检查；未修改连接配置、业务代码或远端数据，未执行迁移及会清空数据的 pytest。
- 执行命令（工作目录 `backend`）：`.venv\Scripts\python.exe -u ..\.devtools\check_connections_20261210.py`。脚本仅用于本地诊断，位于已忽略的 `.devtools/`；输出不包含密码或完整连接串。沙箱内调用未返回结果后，在沙箱外实际执行两次，结果一致。

### MySQL

- 目标：`:3307`，数据库 `devops_ai`。
- 服务可达，但认证未完成，返回 `OperationalError`，错误码 `2061`。
- 驱动明确报告：不允许在不安全连接上获取服务器公钥。当前配置需要受信任的 TLS 连接或固定可信服务器公钥才能继续安全验证；本次未放宽驱动安全选项。
- `SELECT 1` 未执行成功，数据库查询能力未验证。

### Redis

- 目标：`/0`。
- 服务可达，但返回 `AuthenticationError`：要求客户端先认证再执行 `HELLO`。
- 当前生效的 `REDIS_URL` 未配置密码；`PING` 未成功，需配置有效认证信息后复验。

- 本次实际变更仅追加此进度记录；不涉及阶段开发，无需执行前后端完整检查。下一步为补齐上述连接安全与认证配置，再复验；Phase 2 未开始。

## 2026-12-10 — 按用户要求安装本机 MySQL 8.4

- 检查本机未发现已安装的 MySQL 服务或 winget 包；当前 Windows 账号无管理员令牌，因此采用官方 ZIP 本地安装，不注册系统服务，不设置开机自启。
- 来源：`https://dev.mysql.com/downloads/mysql/8.4.html?os=3`，官方包 `mysql-8.4.13.1-winx64.zip`（268.3 MiB）。下载使用官方 HTTPS 地址；MD5 `d05e97a33b1bb0f49d88f09447bc3f9c` 与官方页面一致；`Get-AuthenticodeSignature` 验证 `mysqld.exe` 为 `Valid`，签名者 Oracle America, Inc.。
- 安装目录：`.devtools/mysql-8.4.13.1-winx64/`；实例配置、数据、日志位于 `.devtools/mysql84/`。服务器 `VERSION()` 为 `8.4.13`，启动日志确认更新版本 `8.4.13.1`。
- 仅监听 `127.0.0.1:3306`，禁用 MySQL X 协议；使用 utf8mb4，并启用 `require-secure-transport`。
- 通过禁用网络的初始化实例和本机共享内存连接设置随机 root 密码，配置 `root@localhost` 与 `root@127.0.0.1`；密码不写入命令参数、明文文件或日志。密文保存于 `.devtools/mysql84/root-password.enc`，复用项目 `CredentialCipher` 的 AES-256-GCM，密钥来自现有 `.env` 的 `CREDENTIAL_ENCRYPTION_KEY`，应保留该密钥。
- 新增本机管理工具 `.devtools/manage_mysql84.py` 和 `.devtools/mysql84.ps1`（均在已忽略目录中）。管理工具使用官方客户端与固定本实例 CA 的 `VERIFY_CA` TLS 连接，自动读取加密密码。所有路径按脚本位置计算；没有修改业务代码、远端数据库或项目连接配置。

### 实际验证与管理命令

- `mysqld.exe --no-defaults --version` 成功。
- 官方客户端执行 `SELECT VERSION(), @@version_comment, 1, @@bind_address, @@character_set_server` 成功：`8.4.13`、`MySQL Community Server - GPL`、`1`、`127.0.0.1`、`utf8mb4`。
- `SHOW SESSION STATUS LIKE 'Ssl_cipher'` 返回 `TLS_AES_128_GCM_SHA256`；TLS 连接验证通过。
- `.devtools/mysql84.ps1 status`、`stop`、`start`、`query -Sql 'SELECT VERSION(), 1'` 均实际执行成功；停止后重新启动和认证成功，最终保持运行。
- 如当前终端执行策略限制脚本，可使用 `powershell -ExecutionPolicy Bypass -File .devtools/mysql84.ps1 status`；将末尾 `status` 换为 `start`、`stop`、`query`。`set-password` 交互输入并确认新 root 密码，同时更新加密保存的凭据，不回显密码。
- Python 3.15 + asyncmy 直接连接此实例的 TLS 检查出现 Windows 错误 87，**该驱动路径未通过**；以上成功结果使用 MySQL 官方客户端，不能据此认定应用已完成联调。项目 `.env` 连接仍保持原配置。
- 本次只做本机数据库安装和管理验证，未执行迁移、pytest 或前后端完整检查；未实施 Phase 2。Windows 系统服务、重启后自动运行未配置，重启后使用上述 `start` 命令启动。
