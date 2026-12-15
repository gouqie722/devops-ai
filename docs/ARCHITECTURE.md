# 架构说明

总体架构、职责划分与模块边界以 `SPEC.md` §3、§20 为准。本文件记录实际落地的结构，随阶段更新。

## 运行单元

| 单元 | 代码 | 当前阶段状态 |
|---|---|---|
| frontend | `frontend/`（Vite 构建，Nginx 提供静态文件并反代 `/api`） | Phase 1 |
| api | `backend/app/main.py`（FastAPI + Uvicorn） | Phase 1 |
| migrate | `backend/alembic/`（一次性 `alembic upgrade head`） | Phase 1 |
| mysql | MySQL 8（Compose 内 `mysql:8.4`；本地开发直连测试环境 MySQL），业务状态最终依据 | Phase 1 |
| redis | Redis，健康检查；Streams 调度从 Phase 3 开始 | Phase 1 |
| worker / outbox | `backend/app/worker.py`（`worker` 执行任务，`outbox` 投递、恢复、Webhook 收件箱、UNKNOWN 核验与 Tag 补偿） | Phase 3 引入，Phase 4 扩展 |

## 后端分层

```text
api/v1 (路由，薄)  →  services (业务规则、权限、状态机)  →  models (SQLAlchemy)
                         ↘ integrations (GitLab / Docker / SSH 外部调用)
core: config / db / redis / security / encryption / errors / trace
```

- 路由只做参数解析、依赖注入和响应组装；权限与业务判断在 `services/`。
- Worker（Phase 3）与 API 共享 `services/`，不复制业务规则。

## 发布流程（Phase 4）

| 模块 | 职责 |
|---|---|
| `services/release.py` | 阶段确认（开发完成、测试/验收通过与不通过、退回、取消）、候选冻结与失效、部署申请重试、受控合并触发、`allowed_actions`，以及 Worker 成功后的状态推进 `record_success` |
| `services/approvals.py` | 申请上线、审批与拒绝；审批绑定候选代次、产物、Commit、生产基线与生产产物 |
| `services/rollback.py` | 选择环境历史成功产物发起回滚，生产回滚走审批 |
| `services/reconcile.py` | 管理员基线协调核验，平台不改写 Git |
| `services/promotion.py` | Worker 执行器：`PROMOTE`（受控 fast-forward MR 合并）、`DEPLOY`（复用候选产物部署）、UNKNOWN 远程核验、Tag 补偿 |

任务类型 `tasks.kind`：`DEV`（构建并部署 DEV）、`PROMOTE`、`DEPLOY`。所有类型共用一个 Redis Stream，按项目串行抢占（同一项目同时只运行一个任务）。

```text
开发完成 → deployments(TEST, PENDING) + PROMOTE
PROMOTE: 校验 dev HEAD = 候选、test 可快进 → 复用或创建 MR → GitLab 允许时带 sha 合并
         不允许合并时 → WAITING_MERGE，任务 30 秒后重新检查（不消耗失败重试）
         合并核验 test HEAD = 候选 → DEPLOYING + DEPLOY
DEPLOY:  激活前再次核验分支与阶段 → SSH 原子切换 → 健康检查 → record_success
         TEST 成功：WAITING_TEST → TESTING；UAT 成功：TESTING → ACCEPTANCE；
         PROD 成功：写 released_iterations、迭代 RELEASED、更新生产基线、释放通道
```

test/uat/master 上的 MR 合并或 Push 只有对应已登记的晋级申请才视为合法，否则阻断项目等待管理员协调。

## 运行时适配器（Phase 5）

STATIC、NODE、PYTHON、JAVA 四类项目共用同一个 BuildPipeline（容器内执行安装与构建命令，归档 `artifact_path`）和同一个 DeployPipeline（`integrations/dev_deploy.py`：上传、校验、解压、激活、重启、健康检查、失败恢复）。差异只在推荐构建模板（`services/repository.py` 的 `recommend_build`）和部署时的 Prepare 步骤：

- `prepare_command()` 只对 PYTHON 返回脚本。脚本在解压校验之后、读取当前版本和激活之前运行，在新版本目录内离线创建 `.venv`，只安装产物 `wheelhouse/` 中的 wheel。失败时 `current` 不变。
- NODE 产物包含生产依赖 `node_modules`，JAVA 产物为 `app.jar`，STATIC 为构建后的静态文件，三者不需要 Prepare。
- 平台不在目标机安装运行时。目标机需预装对应的 `python3`（含 venv）、`node` 或 `java`，部署用户需能执行 `systemctl restart -- <service>`。示例项目见 `examples/python`、`examples/node`、`examples/java`。

## 前端页面（Phase 5）

| 路由 | 页面 | 说明 |
|---|---|---|
| `/projects/:id` | 项目详情 | 「环境」Tab 显示四环境卡片（当前 Commit/产物、部署历史、回滚）；「构建与产物」Tab；管理员可在阻断提示中发起基线协调 |
| `/iterations/:iterationId` | 迭代详情 | 四阶段卡片，按钮只按后端 `allowed_actions` 显示；验证记录与部署申请表 |
| `/tasks` | 任务中心 | 任务列表、`?task=<id>` 打开详情抽屉，构建步骤与 SSE 实时日志（`components/TaskLogViewer.tsx`） |
| `/approvals` | 生产审批（仅 ADMIN） | 按每行 `allowed_actions` 显示通过/拒绝 |

前端不推断发布流程状态，所有判断以服务端返回为准。

## 认证与授权（Phase 1）

- 登录后签发短期签名会话令牌，放在 HttpOnly Cookie；另设非 HttpOnly 的 CSRF Cookie，写请求需回传 `X-CSRF-Token`（双提交 + 令牌内绑定）。
- 每个请求从数据库加载用户，禁用即失效。
- 角色校验：`ADMIN` / `DEVELOPER` / `VIEWER`；项目级授权：ADMIN 全部项目，其他角色限 `project_members`。

## 凭据保护

- 密码：Argon2id。
- GitLab PAT（及后续 SSH 私钥、模型 Key、Webhook Secret）：AES-256-GCM，主密钥 `CREDENTIAL_ENCRYPTION_KEY`，AAD 绑定用途，存储格式带版本前缀便于轮换。
- 响应只返回脱敏提示（`****` + 末 4 位）。

## 已知架构限制

- 会话令牌为无状态签名令牌，退出登录只清除浏览器 Cookie；令牌在有效期内若被窃取仍可用（用户被禁用后立即失效）。如需服务端吊销，后续可增加会话表。
