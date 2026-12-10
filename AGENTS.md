# AGENTS.md — DevOps AI 工程约束

本文件约束所有参与本仓库开发的人与 AI Coding Agent。业务与技术规范的唯一来源是 `SPEC.md`；本文件只列出执行层面的强制约束，不复述业务规则。冲突时以 `SPEC.md` 为准。

## 1. 开始工作前

1. 阅读 `SPEC.md`、本文件、`DEVELOPMENT_PLAN.md`、`PROGRESS.md`，核对当前工程实际状态。
2. 只实施 `DEVELOPMENT_PLAN.md` 中当前阶段的任务。不得提前实现后续阶段或 SPEC §25「明确不做的功能」。
3. 不覆盖、不删除用户已有文件。`SPEC.md` 只读。

## 2. 不可擅自改变的业务规则

以下规则若需调整，必须先在 `PROGRESS.md`「待确认事项」中记录并由用户确认：

- 固定四环境与分支映射：DEV↔`dev`、TEST↔`test`、UAT↔`uat`、PROD↔`master`；严格顺序晋级，禁止跨级。
- 不创建、不绑定迭代分支；不实现需求/分支管理。
- 迭代六状态：`DEVELOPING`、`WAITING_TEST`、`TESTING`、`ACCEPTANCE`、`RELEASED`、`CANCELED`；不增加其他主状态；不提供任意修改状态的 CRUD 接口。
- 一个迭代仅一次成功的正式 PROD 上线；上线后永久锁定，修复走新的 FIX 迭代。
- 同一项目同一时间最多一个迭代占用发布通道，由数据库保证，Redis 锁不能作为唯一依据。
- GitLab 只支持一个全局 Personal Access Token；实例地址来自 `GITLAB_BASE_URL`。不实现多凭据、Group/Project Token、OAuth、多实例。
- 候选产物只构建一次，TEST/UAT/PROD 复用同一 Artifact；Fast-forward 晋级、不 squash。
- 生产审批申请人与审批人分离；Agent 确认与生产审批是两个独立授权环节。
- 平台不自动 reset / force-push / revert 仓库，不修改真实仓库保护设置。
- 失败任务不自动触发 AI 分析。

## 3. 技术约束

| 项 | 约束 |
|---|---|
| 后端 | Python 3.15、FastAPI、Pydantic v2、SQLAlchemy 2.x（async + asyncmy）、Alembic；uv 管理依赖并提交 `uv.lock` |
| 数据库 | MySQL 8（≥ 8.0.16，InnoDB、utf8mb4）；连接串 `mysql+asyncmy://...?charset=utf8mb4`；Alembic 版本表 `devops_ai_alembic_version` |
| 前端 | React + TypeScript + Vite + Ant Design + React Router + TanStack Query + Zustand；npm 并提交 `package-lock.json` |
| 队列 | Redis Streams + 自研 Worker；禁止 Celery、RQ、Jenkins、GitLab Runner、LangChain、LangGraph 等替代核心模块的框架 |
| 测试 | 后端 pytest，前端 Vitest；外部服务（GitLab/SSH/LLM/Docker）在测试中可用替身，但正式业务代码路径禁止伪造结果 |
| 目录 | 遵循 SPEC §20；API 与 Worker 共享 `backend/app` 业务代码 |

- 业务状态与权限规则只写在 `backend/app/services/`。API 路由、Worker handler、Agent 工具、React 组件不得复制发布流程逻辑。
- API 普通请求中不得同步执行构建、部署或其他长耗时操作。
- 数据库是业务状态最终依据。状态变更、任务创建与 Outbox 事件同事务写入。
- 不硬编码开发机路径、主机名、密钥。配置通过环境变量（见 `.env.example`），缺少关键配置时启动报错。
- 不为后续阶段预先创建空模块、空接口或无业务用途的抽象。
- **数据库变更记录（2026-12-10，用户确认）**：数据库由 PostgreSQL 改为 MySQL。原因：本地开发与 pytest 直接连接公司测试环境的 MySQL（用户已确认网络可达，不再单独建测试库）；Docker Compose 改为自带 `mysql:8.4` 服务。业务规则不变，只更换数据库实现；SPEC 中涉及数据库的段落已按用户授权同步修改。
- 测试库可能与其他系统共用：只允许操作本平台迁移创建的表；迁移前若发现同名表（`users`、`projects`、`project_members`、`gitlab_settings`、`audit_logs`）而无 `devops_ai_alembic_version`，必须停止并报告。pytest 会清空本平台表数据，结束后用 `scripts/restore-dev-db.ps1` 恢复。

## 4. 安全约束

- 禁止明文保存或输出：GitLab PAT、SSH 私钥/口令、模型 API Key、Webhook Secret、用户密码。任何 API 响应、日志、异常、审计记录、Agent 上下文、构建容器、前端持久化状态都不得出现明文。
- 密码使用 Argon2id；凭据使用 AES-GCM（`cryptography` 库），主密钥来自 `CREDENTIAL_ENCRYPTION_KEY`；禁止自制加密。
- PAT 不拼进 URL、命令行参数或 Git 配置；只向与 `GITLAB_BASE_URL` 匹配的地址发送，不跟随跨域重定向；生产环境不得关闭 TLS 校验。
- 会话：同源 HttpOnly Cookie + CSRF 双提交校验。每个请求在服务端做角色和项目级授权，不依赖前端隐藏按钮。
- 外部地址（GitLab、模型、SSH、健康检查）只允许管理员配置的可信目标，防 SSRF。
- 未经用户明确授权，不得对真实 GitLab 仓库、真实服务器或生产环境执行写操作，不得使用用户真实密钥做测试。

## 5. 编码与验证

- 后端：`uv run ruff check .`、`uv run ruff format --check .`、`uv run mypy app`、`uv run pytest`。
- 前端：`npm run lint`、`npm run typecheck`、`npm run test`、`npm run build`。
- 错误响应统一 `{"code","message","trace_id"}`，状态码语义见 SPEC §17.6。
- 每次提交前运行本阶段相关检查。未能运行的检查必须在 `PROGRESS.md` 写明原因。
- Mock 通过不等于真实集成验证；真实 GitLab/SSH/Docker/LLM 未验证时，必须在 `PROGRESS.md` 明确标注「未验证」。

## 6. 进度记录

每完成一个阶段（或阶段内一个可交付子项），更新 `PROGRESS.md`：实际文件变更、已完成功能、执行命令及结果、未验证项、阻塞、下一阶段任务。不得记录未实际发生的测试结果。
