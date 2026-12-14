# DevOps AI

 AI CI/CD 自动化部署平台（MVP）。业务与技术规范见 [`SPEC.md`](SPEC.md)，工程约束见 [`AGENTS.md`](AGENTS.md)，任务拆分见 [`DEVELOPMENT_PLAN.md`](DEVELOPMENT_PLAN.md)，实际进度见 [`PROGRESS.md`](PROGRESS.md)。

当前进度为 **Phase 3 DEV 构建部署闭环**。开发环境与真实 GitLab、Docker、SSH 的验证情况见 [PROGRESS.md](PROGRESS.md)。

## 目录

```text
backend/    FastAPI + SQLAlchemy + Alembic + MySQL 8（Python 3.15，uv）
frontend/   React + TypeScript + Vite + Ant Design
docs/       ARCHITECTURE / DATABASE / API / DEPLOYMENT
scripts/    本地开发辅助脚本
```

## 本地开发（Windows，无 Docker）

前置：Python 3.15、Node.js 22、Git。uv 可用 `python -m pip install --user uv` 安装，之后以 `python -m uv` 调用。PowerShell 下 npm 用 `npm.cmd`。

1. 数据库：直接连接公司测试环境的 MySQL（≥ 8.0.16），不在本机安装数据库。启动本地 Redis（便携版，放在被忽略的 `.devtools/`，仅监听 127.0.0.1）：

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/dev-services.ps1 start   # status / stop
   ```

   便携版 Redis 需预先放到 `.devtools/`，下载来源见 `docs/DEPLOYMENT.md`。

2. 配置：复制 `.env.example` 为根目录 `.env`；`DATABASE_URL` 与 `TEST_DATABASE_URL` 都填测试环境 MySQL 的连接串（`mysql+asyncmy://user:pass@host:3306/db?charset=utf8mb4`），`REDIS_URL` 改为 `127.0.0.1`，按文件注释生成 `APP_SECRET_KEY`、`CREDENTIAL_ENCRYPTION_KEY`。

3. 后端：

   ```powershell
   cd backend
   python -m uv sync
   python -m uv run alembic upgrade head
   python -m uv run python -m app.cli create-admin --username admin   # 交互输入密码
   python -m uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

   已安装 GNU Make 且已创建 `backend/.venv` 时，可在仓库根目录执行 `make dev` 启动后端并启用热重载。首次初始化分别执行 `make migrate` 迁移数据库、`make admin` 创建管理员。

4. DEV 部署（各开一个终端）：在已经迁移数据库、安装 Docker CLI 并可访问 Docker daemon 的环境运行 `make worker` 和 `make outbox`。本机开发可在根目录 `.env` 设置 `ARTIFACT_ROOT=../.data/artifacts`、`LOG_ROOT=../.data/logs`。配置方法见 [部署文档](docs/DEPLOYMENT.md)。

5. 前端（另开终端）：

   ```powershell
   cd frontend
   npm.cmd ci
   npm.cmd run dev     # http://127.0.0.1:5173，/api 代理到 127.0.0.1:8000
   ```

## Docker Compose

```bash
cp .env.example .env    # 替换全部 CHANGE_ME
docker compose up -d --build
docker compose run --rm api python -m app.cli create-admin --username admin
# 访问 http://127.0.0.1:8080
```

本机尚无 Docker，Compose 与镜像构建未验证，见 `PROGRESS.md`。

## 检查命令

```powershell
# backend
python -m uv run ruff check . ; python -m uv run ruff format --check . ; python -m uv run mypy app ; python -m uv run pytest
# frontend
npm.cmd run lint ; npm.cmd run typecheck ; npm.cmd run test ; npm.cmd run build
```

后端数据库测试需要 `TEST_DATABASE_URL`（必须显式设置，不会回退到 `DATABASE_URL`；本地开发与 `DATABASE_URL` 相同），未设置时相关用例跳过。

pytest 与本地开发共用同一个测试环境库：测试会 `alembic downgrade base` 再 `upgrade head`，并清空本平台的表（包括管理员账号），不会触及库内其他表。测试结束后恢复开发数据：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/restore-dev-db.ps1 -Username admin   # alembic upgrade head + 交互输入密码创建管理员
```
