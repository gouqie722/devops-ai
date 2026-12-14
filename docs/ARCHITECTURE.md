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
| worker / outbox | `backend/app/worker/` | Phase 3 引入 |

## 后端分层

```text
api/v1 (路由，薄)  →  services (业务规则、权限、状态机)  →  models (SQLAlchemy)
                         ↘ integrations (GitLab / Docker / SSH 外部调用)
core: config / db / redis / security / encryption / errors / trace
```

- 路由只做参数解析、依赖注入和响应组装；权限与业务判断在 `services/`。
- Worker（Phase 3）与 API 共享 `services/`，不复制业务规则。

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
