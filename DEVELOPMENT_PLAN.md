# DEVELOPMENT_PLAN.md — 开发任务拆分

依据 `SPEC.md` §23 的七个阶段拆分。每项任务完成后在 `PROGRESS.md` 记录结果。任务编号格式 `P<阶段>-<序号>`。验收编号引用 SPEC §24。

状态标记：`[ ]` 未开始，`[~]` 进行中，`[x]` 完成，`[!]` 阻塞（原因见 PROGRESS.md）。

---

## Phase 1 — 工程初始化

| 编号 | 任务 | 交付物 | 验证 |
|---|---|---|---|
| P1-01 | 检查工作目录，保留已有文件（仅 `SPEC.md`） | — | 目录清单 |
| P1-02 | 工程约束与计划文档 | `AGENTS.md`、`DEVELOPMENT_PLAN.md`、`PROGRESS.md`、`README.md`、`docs/*.md` | 人工检查 |
| P1-03 | 根目录配置 | `.gitignore`、`.env.example`、`docker-compose.yml`、`git init` | `docker compose config`（需 Docker） |
| P1-04 | 后端工程骨架 | `backend/pyproject.toml`、`uv.lock`、`app/main.py`、`app/core/config.py`、统一错误响应、trace_id 中间件 | `uv sync`、ruff、mypy |
| P1-05 | 数据库与迁移 | SQLAlchemy async 引擎、Alembic async env、首个迁移：`users`、`projects`、`project_members`、`gitlab_settings`、`audit_logs` | `alembic upgrade head` 于真实 MySQL（测试环境库） |
| P1-06 | Redis 连接与健康检查 | `GET /api/v1/health`、`GET /api/v1/health/live` | pytest + 真实服务 |
| P1-07 | 认证 | Argon2id 密码、HttpOnly Cookie 会话（签名 JWT）、CSRF 双提交、`/auth/login|logout|me` | pytest |
| P1-08 | 用户管理与 RBAC | `ADMIN/DEVELOPER/VIEWER`、`/users` 管理员接口、防止删除最后管理员 | pytest |
| P1-09 | 项目授权边界 | `require_project_access` 依赖：ADMIN 全部项目，其余仅成员项目；本阶段不提供项目接口 | pytest（服务层单测） |
| P1-10 | 凭据加密 | AES-GCM 加解密工具、关联数据绑定用途 | pytest |
| P1-11 | 单一 GitLab PAT 配置 | `/settings/gitlab` GET/PUT/DELETE、`/settings/gitlab/test`；`GitLabClient.get_current_user`；脱敏、错误分类、审计 | pytest（HTTP 替身）；真实 GitLab 待用户提供 |
| P1-12 | 管理员初始化命令 | `python -m app.cli create-admin`，交互输入密码，无默认密码 | 手动执行 |
| P1-13 | 前端工程骨架 | Vite + React + TS + AntD + Router + TanStack Query + Zustand，ESLint，Vitest | lint、typecheck、test、build |
| P1-14 | 前端登录与主布局 | 登录页、左侧导航、顶部用户信息、路由守卫、API 客户端（CSRF、401 处理） | Vitest |
| P1-15 | 前端工作台与系统设置 | 工作台（健康状态、当前用户）；系统设置：GitLab PAT、用户管理 | Vitest |
| P1-16 | Dockerfile | `backend/Dockerfile`、`frontend/Dockerfile`（Nginx，`/api` 反代，SSE 关闭缓冲） | `docker build`（需 Docker） |
| P1-17 | 启动文档与联调验证 | `README.md`、`docs/DEPLOYMENT.md`；本地启动 API + 前端联调 | 手工/脚本验证 |

不在 Phase 1：项目导入接口、迭代、Worker、Pipeline、Agent、Agent 面板。

| 编号 | 任务 | 交付物 | 验证 |
|---|---|---|---|
| P1-18 | 数据库切换为 MySQL（用户确认的变更） | asyncmy 驱动、MySQL 兼容的 `0001_phase1_initial`、版本表 `devops_ai_alembic_version`、Compose `mysql:8.4`、`scripts/restore-dev-db.ps1`、文档同步 | 测试环境 MySQL 上 pytest、迁移往返与 `alembic check`、HTTP 冒烟 |

Phase 1 状态：P1-01 ~ P1-15、P1-17 `[x]`；P1-18 见 `PROGRESS.md`；P1-03、P1-16 中 Docker 相关验证 `[!]`（本机无 Docker）。P1-11 真实 GitLab 连接 `[!]`（未提供测试实例）。详见 `PROGRESS.md`。

## Phase 2 — 项目与迭代

| 编号 | 任务 |
|---|---|
| P2-01 | 完整 `GitLabClient`：项目、文件、分支、Commit、MR、Webhook、Tag；统一错误类型（认证、权限、冲突、限流、超时） |
| P2-02 | 仓库 URL 规范化与实例匹配；项目导入 `POST /projects`（A02），重复导入拒绝 |
| P2-03 | 四环境分支、保护规则、合并方法（fast-forward）检查；项目类型识别与推荐构建模板 |
| P2-04 | 项目详情/配置、成员管理接口 |
| P2-05 | 服务器管理（加密私钥、主机指纹、SSH 连接测试）与环境配置接口 |
| P2-06 | `/projects/{id}/initialize`：管理员确认后创建缺失环境分支、配置 Webhook、初始基线确认、就绪检查（A03） |
| P2-07 | 迭代模型、NORMAL/FIX 创建、六状态枚举、版本唯一（A04、A13 数据层） |
| P2-08 | 发布通道数据库原子占用与 `/iterations/{id}/activate`（A05） |
| P2-09 | MR 持久化、Webhook 入口（Secret 校验、去重、持久化后快速返回）、补偿查询骨架（A18 数据层） |
| P2-10 | 前端：项目列表/导入、项目详情基础、创建迭代、服务器管理 |

## Phase 3 — CI/CD 最小闭环

| 编号 | 任务 |
|---|---|
| P3-01 | `tasks`、`outbox_events` 表；Outbox 投递器 |
| P3-02 | Redis Streams Worker：消费组、数据库租约抢占、心跳、取消、ACK、XAUTOCLAIM 恢复、有限重试 |
| P3-03 | Pipeline Engine：`PipelineStep`/`PipelineContext`，BuildPipeline（Git 检出、Docker 构建、打包、归档、清理） |
| P3-04 | 产物存储与 manifest、SHA-256、不可覆盖 |
| P3-05 | DeployPipeline：SFTP 上传、校验、解压、原子激活、systemd、健康检查、失败恢复、UNKNOWN 核验 |
| P3-06 | DEV 触发：合法 feature→dev MR 合并事件创建构建部署任务；DEV 手动重试 |
| P3-07 | 任务日志文件、`/tasks` 接口、SSE（Last-Event-ID 补发） |
| P3-08 | React 示例项目及真实 DEV 闭环验证（A06、A17、A19；需用户提供 GitLab/SSH/Docker） |
| P3-09 | docker-compose 增加 worker、outbox 服务 |

## Phase 4 — 完整迭代发布

| 编号 | 任务 |
|---|---|
| P4-01 | 开发完成：冻结候选、`candidate_revision`、TEST 晋级申请（A07） |
| P4-02 | 环境晋级 MR：预期 SHA、fast-forward 校验、受控合并、合并结果核验 |
| P4-03 | TEST/UAT 部署成功推进状态；测试通过/验收通过确认（A08、A09） |
| P4-04 | 生产申请、审批（申请人≠审批人、绑定基线、失效规则）（A11） |
| P4-05 | PROD 部署、唯一上线事实、迭代锁定、Tag 补偿（A12） |
| P4-06 | 退回开发、确认失效、部署失败不推进（A10、A14） |
| P4-07 | 回滚（非生产 / 生产审批）（A15） |
| P4-08 | 取消迭代、基线阻断与管理员协调 `/projects/{id}/reconcile`（A16） |

Phase 4 状态：P4-01 ~ P4-08 代码 `[x]`；依赖数据库的测试与迁移执行 `[!]`（待用户确认可清空测试库平台表），真实 GitLab/SSH 联调 `[!]`。详见 `PROGRESS.md`。

## Phase 5 — 多语言与前端完善

| 编号 | 任务 |
|---|---|
| P5-01 | Python / Java / Node 构建与部署策略及示例项目（A20） |
| P5-02 | 项目详情、迭代详情（四阶段卡片、按 `allowed_actions` 展示按钮）、环境卡片 |
| P5-03 | 任务中心与实时日志 |
| P5-04 | 服务器、模型设置、审批界面 |

Phase 5 状态：P5-01 ~ P5-04 代码 `[x]`（最小闭环）；P5-04 模型设置界面 `[!]`（模型配置表与接口属于 P6-01，后端缺失，见 `PROGRESS.md`「待确认事项」）；依赖数据库的测试 `[!]`（按用户要求本阶段不验证测试库）；Python/Node/Java 示例的真实 Docker 构建与 SSH 部署 `[!]`（Docker 按用户决定最后处理）。详见 `PROGRESS.md`。

## Phase 6 — AI Agent

| 编号 | 任务 |
|---|---|
| P6-01 | 模型配置表与接口、OpenAI 兼容 ModelProvider、连接及 Tool Calling 测试 |
| P6-02 | ToolRegistry、ToolExecutor、Policy、ContextManager、AgentEngine 循环（8 轮 / 16 次限制） |
| P6-03 | 会话、消息、运行、工具调用、PendingAction 持久化；确认/拒绝幂等 |
| P6-04 | 7 个只读工具 + `request_deployment`（A21、A22） |
| P6-05 | Agent SSE 事件 |
| P6-06 | React 全局 Agent 面板、确认卡片、错误展示 |

## Phase 7 — 验收与交付

| 编号 | 任务 |
|---|---|
| P7-01 | 单元、集成、必要的 Playwright 端到端测试 |
| P7-02 | 异常测试：重复 Webhook、Worker 崩溃、审批失效、分支漂移（A18、A19） |
| P7-03 | 四类语言示例真实构建部署验证（需运行环境） |
| P7-04 | Agent 权限、确认幂等、工具安全测试（A23、A24） |
| P7-05 | 文档：启动说明、环境前置、生产安全边界、已知限制 |
