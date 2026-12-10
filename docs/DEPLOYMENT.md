# 部署与运行

平台自身部署边界见 `SPEC.md` §21、§22。本文件记录实际可用的启动方式，随阶段更新。

## 配置项

见根目录 `.env.example`。后端启动时校验：

| 变量 | 规则 |
|---|---|
| `DATABASE_URL` | 必填，`mysql+asyncmy://user:pass@host:3306/db?charset=utf8mb4`（MySQL ≥ 8.0.16） |
| `TEST_DATABASE_URL` | 仅 pytest 使用；本地开发与 `DATABASE_URL` 相同（共用测试环境库） |
| `REDIS_URL` | 必填 |
| `APP_SECRET_KEY` | 必填，≥ 32 字符，不得含 `CHANGE_ME` |
| `CREDENTIAL_ENCRYPTION_KEY` | 必填，URL-safe Base64，解码为 32 字节（AES-256-GCM） |
| `GITLAB_BASE_URL` | 必填，https；仅 `APP_ENV=development/test` 允许 http |
| `PUBLIC_BASE_URL` | 必填 |
| `APP_ENV` | 缺省 `production`；production 下 Cookie 带 `Secure`、关闭 OpenAPI 文档 |
| `SESSION_TTL_SECONDS` | 缺省 28800 |

缺失或非法时启动报错，只列字段名与原因，不输出值。PAT 和后续的模型密钥通过管理界面保存，不写入 `.env`。

## Docker Compose（可信本地/测试环境）

服务：`mysql`（`mysql:8.4`，utf8mb4，带 healthcheck）、`redis`、`migrate`（一次性 `alembic upgrade head`）、`api`、`frontend`（Nginx，`127.0.0.1:8080`）。数据库与 Redis 不暴露端口；API 不挂载 Docker Socket。`worker`、`outbox` 在 Phase 3 加入。

```bash
cp .env.example .env            # 替换全部 CHANGE_ME；DATABASE_URL 主机为 mysql，密码与 MYSQL_PASSWORD 一致；另设 MYSQL_ROOT_PASSWORD
docker compose up -d --build
docker compose run --rm api python -m app.cli create-admin --username admin
```

首个管理员只能通过 CLI 创建（交互输入两次密码，或 `--password-stdin`），没有默认密码。

本 Compose 不是完整生产安全架构。正式环境应拆分构建主机与持有部署凭据的控制主机，使用可信 TLS，并在反向代理层启用 HTTPS。

**状态：本机无 Docker，Compose 与镜像构建尚未验证。**

## Windows 本地开发（无 Docker）

数据库：直接连接公司测试环境的 MySQL（≥ 8.0.16），在 `.env` 中把 `DATABASE_URL` 与 `TEST_DATABASE_URL` 设为同一个 `mysql+asyncmy://...?charset=utf8mb4` 连接串。该库可能与其他系统共用，本平台只操作自己迁移创建的表（版本表 `devops_ai_alembic_version`）。运行 pytest 会清空本平台表（包括管理员），之后执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/restore-dev-db.ps1 -Username admin   # upgrade head + 交互创建管理员
```

**测试环境连接的安全折衷（用户已确认接受，仅限测试环境）**：测试库 MySQL 8.4 使用默认的 `caching_sha2_password` 认证插件；在非 TLS 连接上首次完整认证需要服务器 RSA 公钥，asyncmy 默认拒绝获取（错误 2061）。asyncmy 的 TLS 在本机 Windows 上握手失败（WinError 87），因此当前连接串追加了 `&allow_public_key_retrieval=true`。风险：公钥从服务器获取，中间人可替换公钥截获密码；连接本身不加密，而数据库位于公网地址。建议：

- 在服务器防火墙/安全组限制 3307 端口的来源 IP，只允许开发机与必要的 CI 地址；
- 该数据库账号只授予 `devops_ai` 库的权限，不复用其他系统账号；
- 后续改为固定服务器公钥（`server_public_key`）或可用的 TLS 连接后，去掉 `allow_public_key_retrieval`；
- 生产环境不得使用该参数，必须使用 TLS。

Redis：`scripts/dev-services.ps1 start|stop|status` 管理 `.devtools/` 下的便携版 Redis，仅监听 127.0.0.1，不安装系统服务、不改 PATH。需要预先放置：

| 组件 | 位置 | 来源（Phase 1 实际使用） |
|---|---|---|
| Redis | `.devtools/redis/redis-server.exe` | tporadowski/redis Windows 版 5.0.14.1 |

Phase 1 早期使用的便携 PostgreSQL（`.devtools/pgsql`、`.devtools/pgdata`）已停用，脚本不再管理；这些文件保留在本机，是否删除由用户决定。

注意：Redis 5.0 不支持 `XAUTOCLAIM`（需要 ≥ 6.2）。Phase 3 引入 Redis Streams Worker 前必须换成 Redis ≥ 6.2（Docker / WSL2 或较新的 Windows 构建）。

后端与前端启动步骤见 `README.md`。

## Nginx（前端镜像）

`frontend/nginx/default.conf`：SPA 回退；`/api/` 反代 `http://api:8000`；以 `/events` 结尾的 API 路径（SSE）关闭缓冲、`proxy_read_timeout 3600s`；基础安全头。
