# PROGRESS.md — 实际开发进度

只记录实际发生的工作和测试结果。任务编号见 `DEVELOPMENT_PLAN.md`。

## 当前阶段

- Phase 1 — 工程初始化：**已完成**（Docker 与真实 GitLab 验证受环境阻塞，见下）。
- 下一阶段：Phase 2 — 项目与迭代（未开始）。

## 开发环境（实测）

| 工具 | 结果 |
|---|---|
| Python | 3.15.0（Windows 原生） |
| uv | 未预装；`python -m pip install --user uv` 安装 0.13.13，以 `python -m uv` 调用 |
| Node.js / npm | v22.22.1 / 10.9.4（PowerShell 执行策略禁止 `npm.ps1`，使用 `npm.cmd`） |
| Git | 2.46.0 |
| Docker / WSL2 | **未安装** |
| PostgreSQL | 便携版 17.12（EnterpriseDB binaries），`.devtools/`，127.0.0.1:5432 |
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

## Phase 2 任务（下一阶段）

见 `DEVELOPMENT_PLAN.md` P2-01 ~ P2-10：完整 GitLabClient；仓库 URL 规范化与项目导入；四环境分支、保护规则与 fast-forward 合并方法检查；项目类型识别；服务器管理与 SSH 连接测试；项目初始化与就绪检查；NORMAL/FIX 迭代与六状态；发布通道数据库原子占用；MR 持久化、Webhook 校验与幂等；对应前端页面。

Phase 2 中真实 GitLab 导入与 Webhook、真实 SSH 连接测试需要用户提供隔离的测试 GitLab 实例/仓库与测试服务器；未提供时以替身测试并标注未验证。

## 待确认事项

（暂无）
