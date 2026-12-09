# 数据库说明

PostgreSQL + SQLAlchemy 2.x（async，asyncpg 驱动）+ Alembic。规范见 `SPEC.md` §16。本文件按阶段记录已实现的表。

## 通用约定

- 主键 UUID（`gitlab_settings` 单例表除外，固定 `id = 1`）。
- 时间列均为 `timestamptz`，按 UTC 写入；`created_at` / `updated_at` 由应用写入并带数据库默认值 `now()`。
- 约束命名规范（`app/models/base.py`）：`pk_<表>`、`uq_<表>_<列>`、`ix_<表>_<列>`、`fk_<表>_<列>_<引用表>`、`ck_<表>_<名称>`。
- 枚举以 `VARCHAR + CHECK` 存储（非 PostgreSQL 原生 ENUM），便于后续迁移增加取值。
- 禁止在任何表中保存明文秘密。凭据只保存 AES-256-GCM 密文（`v1.` + base64url(nonce‖ciphertext)，AAD 绑定用途字符串）。
- 迁移：`cd backend && alembic upgrade head`；回退：`alembic downgrade base`。连接串取自 `DATABASE_URL`。

## Phase 1（迁移 `0001_phase1_initial`）

### users

| 列 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| username | varchar(64) | 保留原始大小写；唯一索引 `ix_users_username_lower` 建在 `lower(username)` 上（大小写不敏感唯一） |
| password_hash | varchar(255) | Argon2id 哈希 |
| role | varchar(16) | `ADMIN` / `DEVELOPER` / `VIEWER`（`ck_users_user_role`） |
| enabled | boolean | 默认 `true`；禁用后会话立即失效（每个请求重新加载用户） |
| created_at / updated_at | timestamptz | |

### projects（Phase 1 最小列）

| 列 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| gitlab_project_id | bigint | 唯一（`uq_projects_gitlab_project_id`，本版单 GitLab 实例） |
| repository_url | varchar(512) | 规范化后的 HTTPS 仓库地址 |
| name | varchar(255) | |
| description | text 可空 | |
| created_at / updated_at | timestamptz | |

SPEC §16.1 中的其余列（project_type、build_config、active_iteration_id、readiness_status、blocked_reason、release_baseline_sha、current_production_*、encrypted_webhook_secret）在 Phase 2 迁移中追加。本阶段没有项目 API，表仅用于项目级授权边界（`require_project_access`）。

### project_members

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | uuid FK → projects.id（ON DELETE CASCADE） | 复合主键 `pk_project_members(project_id, user_id)` |
| user_id | uuid FK → users.id（ON DELETE CASCADE） | 索引 `ix_project_members_user_id` |
| created_at | timestamptz | |

授权规则：ADMIN 可访问全部项目；DEVELOPER / VIEWER 仅可访问自己是成员的项目。

### gitlab_settings（单例）

| 列 | 类型 | 说明 |
|---|---|---|
| id | smallint PK | 固定为 1（`ck_gitlab_settings_singleton: id = 1`），保证 PAT 配置仅一条 |
| encrypted_pat | text | PAT 密文，AAD = `gitlab_settings.pat` |
| token_hint | varchar(16) | 脱敏标识：`****` + 末 4 位（Token 不足 8 位时仅 `****`） |
| last_test_at | timestamptz 可空 | 最近一次对已保存 PAT 的连接测试时间 |
| last_test_result | varchar(32) 可空 | `SUCCESS` / `INVALID_TOKEN` / `INSUFFICIENT_PERMISSION` / `NETWORK_ERROR` / `TIMEOUT` / `TLS_ERROR` / `UNEXPECTED_RESPONSE` |
| updated_by | uuid FK → users.id 可空（ON DELETE SET NULL） | |
| updated_at | timestamptz | 最近一次保存/替换时间（连接测试不改变该值） |

保存/替换 PAT 时清空 `last_test_*`；清除配置时删除该行（行不存在即“未配置”）。GitLab 地址不入库，运行时使用 `GITLAB_BASE_URL`。

### audit_logs

| 列 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | |
| actor_user_id | uuid FK → users.id 可空（ON DELETE SET NULL） | 未知用户登录失败、CLI 创建管理员等场景为空 |
| source | varchar(16) | `USER` / `AGENT` / `SYSTEM` / `WEBHOOK` |
| action | varchar(64) | 如 `auth.login`、`user.create`、`user.update`、`gitlab_settings.update`、`gitlab_settings.clear`、`gitlab_settings.test` |
| resource_type | varchar(64) | 如 `user`、`gitlab_settings` |
| resource_id | varchar(128) 可空 | |
| result | varchar(16) | `SUCCESS` / `FAILURE` |
| trace_id | varchar(64) 可空 | 与响应头 `X-Trace-Id` 一致 |
| detail | jsonb | 非秘密的补充信息（如 token_hint、变更字段、失败原因）；禁止写入密码、PAT 等明文 |
| created_at | timestamptz | |

索引：`ix_audit_logs_created_at`、`ix_audit_logs_resource(resource_type, resource_id)`、`ix_audit_logs_action`、`ix_audit_logs_actor_user_id`。
