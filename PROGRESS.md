# PROGRESS.md — 实际开发进度

只记录实际发生的工作和测试结果。任务编号见 `DEVELOPMENT_PLAN.md`。

## 当前阶段

- Phase 1 — 工程初始化：**已完成**（Docker 与真实 GitLab 验证受环境阻塞，见下）。
- Phase 2 — 项目与迭代：**代码已实现**。真实 MySQL 迁移与 GitLab/SSH 联调待验证。
- Phase 3 — CI/CD 最小闭环已实现，测试 MySQL 已迁移。真实 GitLab、Docker、SSH 的端到端验证待环境具备后执行。
- Phase 4 — 完整迭代发布：**代码已实现**（2026-12-15）。迁移 `0004_phase4_release` 尚未在测试 MySQL 执行，依赖数据库的 Phase 4 测试尚未运行（见「待确认事项」）。
- Phase 5 — 多语言与前端完善：**最小闭环代码已实现**（2026-12-15）。按用户要求本阶段不验证测试库，依赖数据库的测试未运行；模型设置界面因后端属于 Phase 6 而未做（见「待确认事项」）。
- 用户决定（2026-12-15）：Docker 相关的安装与验证（Compose、镜像构建、真实 Docker 构建）放到最后处理，先继续开发后续阶段。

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

## Phase 4 — 完整迭代发布（2026-12-15）

### 交付

- **P4-01 开发完成**：`complete-development` 核验通道、无在途任务、dev 分支受保护且 GitLab 原生 CI 已停用、dev HEAD 等于 DEV 实际运行 Commit、DEV 健康检查（单次请求）。通过后 `candidate_revision` 加一，冻结候选 Commit 与产物，状态进入 WAITING_TEST，同事务创建 TEST 晋级申请、PROMOTE 任务和 Outbox 事件。重复请求返回已有申请。
- **P4-02 环境晋级 MR**：PROMOTE 任务核验源分支 HEAD 等于候选、目标分支受保护且可 fast-forward，复用已登记或已打开的 MR，否则创建（禁用 squash、不删除源分支）。GitLab 显示可合并时带 `sha` 调用合并；合并请求超时或网络错误时先读 MR 状态再判断。GitLab 规则未满足时申请进入 WAITING_MERGE，任务 30 秒后重新检查且不消耗失败重试。合并后核验目标 HEAD 等于候选，再创建 DEPLOY 任务复用同一产物。
- **P4-03 TEST/UAT**：DEPLOY 激活前再次核验目标分支、阶段、候选代次和服务器快照。TEST 成功 WAITING_TEST→TESTING，UAT 成功 TESTING→ACCEPTANCE。`pass-test` 要求 TEST 正在运行候选产物，记录确认并创建 UAT 申请；`pass-acceptance` 要求 UAT 正在运行候选产物。
- **P4-04 生产审批**：`request-release` 要求测试和验收确认有效，创建 AWAITING_APPROVAL 申请与审批。审批绑定候选代次、产物、Commit、生产基线和生产产物，有效期 24 小时。申请人审批返回 403；数据库 CHECK 约束保证审批人不等于申请人。候选、基线或生产实际版本变化时审批失效。审批前 master 不会被合并。
- **P4-05 PROD 上线**：同一事务写入 `released_iterations`（每个迭代唯一）、迭代 RELEASED、项目实际生产产物与 Commit、新发布基线。四个分支都指向候选时释放通道，否则阻断等待协调。Tag 由 outbox 进程补偿创建；已存在且指向其他 Commit 时记为 CONFLICT，不覆盖、不重新部署。
- **P4-06 退回与失效**：`reject-test`、`reject-acceptance`、`return-to-development` 取消待执行任务，把未完成申请改为 SUPERSEDED，审批改为 INVALIDATED，确认写入失效时间，并尽力关闭 GitLab 中的旧 MR。部署失败只更新申请状态，不推进迭代。PROD 部署失败且审批仍有效时可重试同一产物。
- **P4-07 回滚**：`POST /environments/{id}/rollback` 只能选择该环境历史成功部署过的产物，复用 DeployPipeline，记录 ROLLBACK。非生产直接执行；生产需审批，成功后更新实际生产版本并阻断项目等待协调，原迭代保持 RELEASED。
- **P4-08 取消与协调**：管理员取消迭代时，若代码可能已进入环境分支则阻断项目。`POST /projects/{id}/reconcile` 核验无未完成任务与申请、master 代码树与实际生产一致（GitLab compare），以及四分支对齐（无活动迭代）或满足 master ⊑ uat ⊑ test ⊑ dev（活动迭代为 DEVELOPING），通过后记录新基线并解除阻断。平台不改写 Git。
- **Webhook**：test/uat/master 上的 MR 合并或 Push 只有对应已登记的晋级申请才合法，否则阻断项目。候选冻结后 dev 分支再有合并也会阻断项目。
- **UNKNOWN 核验扩展到所有环境**：远程仍是前一正常版本且健康时，任务改为 FAILED 并解除对应阻断；仍无法判断时保持 UNKNOWN。
- `GET /iterations/{id}` 返回候选、四环境阶段、当前确认和 `allowed_actions`。

### 实现取舍（未改变 AGENTS §2 业务规则）

1. Phase 3 的 `deployments` 改名为 `deployment_attempts`，`deployments` 改为 SPEC §16.1 的部署申请，一个申请可有多次执行。迁移回填既有 DEV 任务。
2. 审批有效期固定 24 小时，未做配置项。
3. 非生产回滚在该环境承载当前迭代验证时拒绝（TEST 从 WAITING_TEST 起，UAT 从 TESTING 起），需先退回开发，避免回滚悄悄改变已完成的确认。
4. master 已合并本候选但尚未上线时拒绝退回开发，须先由管理员协调生产基线（SPEC §9.3）。
5. `POST /iterations/{id}/deployments` 仍只用于 DEV 手动部署；TEST/UAT/PROD 申请通过阶段确认接口创建，重试使用 `POST /deployments/{id}/retry`。Phase 6 的 `request_deployment` 工具需要时再扩展。
6. 所有任务类型仍共用 Phase 3 的 Redis Stream（`cicd:queue:dev`），按项目串行抢占；PROMOTE 受 `CONTROL_CONCURRENCY` 限制。
7. 前端未改动。迭代详情的四阶段卡片和按钮属于 P5-02。

### 文件变更

| 路径 | 内容 |
|---|---|
| `backend/alembic/versions/0004_phase4_release.py` | 新迁移 |
| `backend/app/models/pipeline.py`、`release.py`、`delivery.py`、`project.py` | 部署申请与执行、确认、审批、上线事实、候选字段 |
| `backend/app/services/release.py`、`approvals.py`、`rollback.py`、`reconcile.py`、`promotion.py` | 新增业务服务与 Worker 执行器 |
| `backend/app/services/pipeline_runner.py`、`task_queue.py`、`dev_pipeline.py`、`dev_webhooks.py`、`iteration.py` | 按任务类型抢占与失败处理、DEV 申请记录、环境分支事件核验 |
| `backend/app/integrations/gitlab/client.py`、`dev_deploy.py` | 关闭 MR、代码树比较、Tag 查询；读取远程当前版本 |
| `backend/app/api/v1/release.py`、`projects.py`、`delivery.py`、`pipeline.py`、`router.py`；`backend/app/schemas/release.py`、`delivery.py`；`backend/app/worker.py` | 接口与 Worker 接线 |
| `backend/tests/test_phase4.py`、`backend/tests/conftest.py` | Phase 4 测试与清表顺序 |
| `docs/API.md`、`docs/DATABASE.md`、`docs/ARCHITECTURE.md` | 文档 |

### 实际检查

- `uv sync --locked` 在 D 盘新检出的仓库重建 `backend/.venv`。
- `ruff check .`、`ruff format --check .` 通过；`mypy app`（strict）71 个源文件无问题。
- `SKIP_DATABASE_TESTS=1 pytest -q -rs`：62 passed，56 skipped。新增 12 项不依赖数据库的测试通过：审批绑定与失效、GitLab 可合并判断、Tag 命名、MR 创建冲突后复用、合并超时后读取 MR 状态、代码树比较、未登记 Push 与未登记 MR 合并阻断项目。
- Alembic 离线生成 `0003→0004` 升级 SQL 和 `0004→0003` 降级 SQL 均成功，并人工检查了生成的 DDL 与回填语句。
- 使用占位配置构建应用并生成 OpenAPI：52 个路径，无重复 operationId，Phase 4 路由全部注册。

### 未验证

- **数据库相关测试未运行**：`test_phase4.py` 中 3 个端到端用例（完整上线且四环境复用同一产物、测试不通过使候选和排队晋级失效、VIEWER 越权与未登记 master Push 阻断）需要真实 MySQL，会清空平台表。迁移 `0004` 也未在测试库执行，`alembic check` 未运行。
- **真实 GitLab 未验证**：MR 创建、`detailed_merge_status`、带 sha 合并、审批规则下的等待、compare 与 Tag 接口只用替身验证。
- **真实 SSH 与 Docker 未验证**：端到端用例把 SSH 激活替换为只执行激活前检查的桩。Docker 按用户决定最后处理。
- 前端未改动，因此未运行前端检查（本次检出也没有 `node_modules`）。

## Phase 5 — 多语言与前端完善（2026-12-15）

用户要求：多个子代理并行实现最小闭环，测试库先不验证。后端与前端两条轨道在同一工作区完成，两轨评审结论均为 APPROVED（后端第 1 轮评审指出示例 systemd unit 只监听 `127.0.0.1`，平台 Worker 无法直连 `health_url`，第 2 轮改为 `HOST=0.0.0.0` 后通过）。本阶段没有表结构变更，没有新迁移。Phase 4 的未提交改动保留在工作区，本阶段在其上追加修改，未提交。

### 交付

- **P5-01 多语言构建与部署策略**：`recommend_build` 的推荐模板调整为产物可在目标机直接运行。NODE 只保留生产依赖并删除 `node_modules/.bin` 符号链接，产物目录为 `.`；PYTHON 在构建容器内把依赖打成 `wheelhouse/` 并 `compileall`；Maven/Gradle 把可执行 jar 复制为 `devops-dist/app.jar`。STATIC 不变。DeployPipeline 新增只对 PYTHON 生效的 Prepare 步骤：解压校验后、激活前在新版本目录离线创建 `.venv`，只用 `--no-index --no-deps` 安装产物内 wheel，`.devops-prepared` 保证幂等，失败为 `RELEASE_PREPARE_FAILED` 且 `current` 不变。四类项目仍共用同一 Build/DeployPipeline。
- **示例项目（A20）**：`examples/python`（标准库 HTTP 服务）、`examples/node`（`node:http`，无依赖）、`examples/java`（`com.sun.net.httpserver`，Maven，无依赖），均提供 `/health`、systemd unit（`HOST=0.0.0.0`，端口 8101/8102/8103）、Nginx 片段和 README（推荐构建配置、环境配置、目标机前置条件、验证状态）。
- **前端所需只读接口**：`GET /approvals`（仅 ADMIN，待处理生产审批，含 `allowed_actions`，申请人本人为空）与 `GET /environments/{id}/deployments`（项目成员，环境部署历史）。规则只在 `services/approvals.py`、`services/release.py`。
- **P5-02 项目与迭代详情**：迭代详情页 `/iterations/:iterationId`，四阶段卡片显示当前运行 Commit/产物、申请状态、错误码、恢复结果、审批与 MR 链接、任务链接；按钮只按 `allowed_actions` 显示，需要原因的动作弹出必填原因框；验证记录与部署申请表。项目详情「环境」Tab 增加四环境卡片（部署历史、ADMIN/DEVELOPER 回滚，候选产物取历史成功且非当前的产物），新增「构建与产物」Tab，ADMIN 可在阻断提示中发起基线协调。迭代列表增加「详情」链接。
- **P5-03 任务中心**：`/tasks` 列表（项目筛选、5 秒刷新），`?task=<id>` 打开详情抽屉，显示构建步骤、部署执行状态和共享的 SSE 实时日志组件 `TaskLogViewer`；ADMIN/DEVELOPER 可取消排队/运行中任务、重试失败或取消的 PROMOTE/DEPLOY 任务。
- **P5-04 审批界面**：`/approvals`（仅 ADMIN，菜单「生产审批」），按每行 `allowed_actions` 显示通过/拒绝，本人申请显示「本人申请，需其他管理员审批」。服务器管理沿用已有 `ServersPage`，未改。**模型设置界面未做**（后端属于 P6-01，见「待确认事项」）。

### 文件变更

| 路径 | 内容 |
|---|---|
| `backend/app/services/repository.py` | 推荐构建模板 |
| `backend/app/integrations/dev_deploy.py` | `prepare_command()`、Prepare 步骤；`remote()` 新增 `time_limit` 参数（计划写作 `timeout`，因 ruff ASYNC109 改名） |
| `backend/app/schemas/release.py`、`backend/app/services/approvals.py`、`backend/app/services/release.py`、`backend/app/api/v1/release.py` | `PendingApprovalOut`、`approval_actions()`、`list_pending()`、`list_environment_deployments()` 与两个 GET 路由 |
| `backend/tests/test_phase5.py` | 16 个不依赖数据库的用例 + 1 个数据库用例 |
| `examples/python/**`、`examples/node/**`、`examples/java/**` | 三个示例项目（新建） |
| `frontend/src/types/delivery.ts`、`api/delivery.ts`、`api/tasks.ts`、`utils/labels.ts` | 类型、API 客户端、状态与动作中文标签 |
| `frontend/src/components/TaskLogViewer.tsx`、`components/ReasonModal.tsx` | 共享日志组件（从 `DevPipelinePanel` 抽出）、必填原因弹窗 |
| `frontend/src/pages/iterations/IterationDetailPage.tsx`、`pages/projects/EnvironmentCards.tsx`、`ProjectHistory.tsx`、`pages/tasks/TasksPage.tsx`、`pages/approvals/ApprovalsPage.tsx` 及 4 个 `.test.tsx` | 新页面与测试 |
| `frontend/src/pages/projects/ProjectPage.tsx`、`ProjectIterations.tsx`、`DevPipelinePanel.tsx`、`router/AppRoutes.tsx`、`layouts/MainLayout.tsx`、`test/setup.ts` | 接入新页面与菜单、EventSource 测试替身 |
| `docs/API.md`、`docs/ARCHITECTURE.md`、`DEVELOPMENT_PLAN.md` | 文档 |

未改：`backend/alembic/**`、`pyproject.toml`、`uv.lock`、`package.json`、`package-lock.json`、`examples/react-dev/**`、`SPEC.md`。

### 实际检查（两轨合并后）

- 后端 `cmd /c d:\devops-ai\.devtools\check.cmd p5c-final1`（输出 `.devtools\check-p5c-final1.txt`）：`ruff check` All checks passed!；`ruff format --check` 92 files already formatted；`mypy app` Success: no issues found in 71 source files；`SKIP_DATABASE_TESTS=1 pytest` **78 passed, 57 skipped**（Phase 4 为 62 passed、56 skipped）。四段均 EXIT 0。
- 前端 `cmd /c d:\devops-ai\.devtools\p5b-check.cmd p5c-final1`（输出 `.devtools\p5b-check-p5c-final1.txt`）：`npm run lint` EXIT 0；`npm run typecheck` EXIT 0；`npm run test` **10 files / 47 tests passed**（此前 6 文件 33 项）EXIT 0；`npm run build` built in 5.55s，EXIT 0。
- 前端轨道的基线运行中，未改动的 `UserManagementTab.test.tsx > 创建用户前校验用户名格式` 超时一次（30000ms），之后三次完整运行均通过。
- 示例项目（`.devtools\p5a-examples.txt`）：Python `unittest` 1 项 OK；Node v22.22.1 `node --check` 通过、`node --test` 1 pass；Java 21 用 `javac` + `jar` 打包后 `java -jar`（PORT=18103），`/health` 返回 200 `{"status":"ok"}`。

### 未验证

- **数据库测试未运行**（用户要求本阶段不验证测试库）：所有依赖 MySQL 的用例被 `SKIP_DATABASE_TESTS=1` 跳过，包括 `test_phase5::test_phase5_read_endpoints`；`/approvals` 与 `/environments/{id}/deployments` 的 SQL 未在 MySQL 上执行过。未执行任何 alembic 命令。
- **Docker 未验证**（用户决定最后处理，本机无 Docker/WSL）：NODE、PYTHON、Maven、Gradle 新模板均未在构建容器中运行。`mvn package` 与 Gradle 构建未验证（本机无 mvn/gradle）。
- **目标机未验证**：Prepare（`python3 -m venv`、离线安装 wheel）、systemd 重启、Nginx、SSH 部署均未在真实服务器执行；未对任何真实服务器或 GitLab 执行写操作。
- **前端未联调**：页面只用 `mockFetch` 与 EventSource 替身测试，未与真实后端联调，未在真实浏览器中人工检查。

## 待确认事项

1. 是否允许对测试环境 MySQL 执行 `alembic upgrade head`（`0003_phase3_cicd` → `0004_phase4_release`），并运行会清空本平台表的完整 pytest（结束后用 `scripts/restore-dev-db.ps1` 恢复并重建管理员）。确认前 Phase 4 与 Phase 5 的数据库测试保持未运行。
2. P5-04 的「模型设置」界面缺少后端：模型配置表与接口属于 Phase 6 的 P6-01，本阶段未实现后端，也未做前端界面或占位 Tab。是提前在 Phase 5 实现模型配置后端，还是随 Phase 6 一起做，请用户确认。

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
