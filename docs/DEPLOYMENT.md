# 部署与运行

平台自身部署边界见 `SPEC.md` §21、§22。本文件记录实际可用的启动方式，随阶段更新。

## 配置项

见根目录 `.env.example`。后端启动时校验：

| 变量 | 规则 |
|---|---|
| `DATABASE_URL` | 必填，`postgresql+asyncpg://` |
| `REDIS_URL` | 必填 |
| `APP_SECRET_KEY` | 必填，≥ 32 字符，不得含 `CHANGE_ME` |
| `CREDENTIAL_ENCRYPTION_KEY` | 必填，URL-safe Base64，解码为 32 字节（AES-256-GCM） |
| `GITLAB_BASE_URL` | 必填，https；仅 `APP_ENV=development/test` 允许 http |
| `PUBLIC_BASE_URL` | 必填 |
| `APP_ENV` | 缺省 `production`；production 下 Cookie 带 `Secure`、关闭 OpenAPI 文档 |
| `SESSION_TTL_SECONDS` | 缺省 28800 |

缺失或非法时启动报错，只列字段名与原因，不输出值。PAT 和后续的模型密钥通过管理界面保存，不写入 `.env`。

## Docker Compose（可信本地/测试环境）

服务：`postgres`、`redis`、`migrate`（一次性 `alembic upgrade head`）、`api`、`frontend`（Nginx，`127.0.0.1:8080`）。数据库与 Redis 不暴露端口；API 不挂载 Docker Socket。`worker`、`outbox` 在 Phase 3 加入。

```bash
cp .env.example .env            # 替换全部 CHANGE_ME，POSTGRES_PASSWORD 与 DATABASE_URL 一致
docker compose up -d --build
docker compose run --rm api python -m app.cli create-admin --username admin
```

首个管理员只能通过 CLI 创建（交互输入两次密码，或 `--password-stdin`），没有默认密码。

本 Compose 不是完整生产安全架构。正式环境应拆分构建主机与持有部署凭据的控制主机，使用可信 TLS，并在反向代理层启用 HTTPS。

**状态：本机无 Docker，Compose 与镜像构建尚未验证。**

## Windows 本地开发（无 Docker）

`scripts/dev-services.ps1 start|stop|status` 管理 `.devtools/` 下的便携版服务，仅监听 127.0.0.1，不安装系统服务、不改 PATH。需要预先放置：

| 组件 | 位置 | 来源（Phase 1 实际使用） |
|---|---|---|
| PostgreSQL 17 | `.devtools/pgsql/bin/` | EnterpriseDB 官方 Windows binaries zip（`postgresql-17.12-1-windows-x64-binaries.zip`） |
| Redis | `.devtools/redis/redis-server.exe` | tporadowski/redis Windows 版 5.0.14.1 |

首次 `start` 时初始化数据目录，生成超级用户 `devops` 的随机密码（`.devtools/pg-password.txt`），创建 `devops` 与 `devops_test` 库。

注意：Redis 5.0 不支持 `XAUTOCLAIM`（需要 ≥ 6.2）。Phase 3 引入 Redis Streams Worker 前必须换成 Redis ≥ 6.2（Docker / WSL2 或较新的 Windows 构建）。

后端与前端启动步骤见 `README.md`。

## Nginx（前端镜像）

`frontend/nginx/default.conf`：SPA 回退；`/api/` 反代 `http://api:8000`；以 `/events` 结尾的 API 路径（SSE）关闭缓冲、`proxy_read_timeout 3600s`；基础安全头。
