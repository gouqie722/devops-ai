# 数据库说明

MySQL 8（≥ 8.0.16，InnoDB、utf8mb4）+ SQLAlchemy 2.x（async，asyncmy 驱动）+ Alembic。规范见 `SPEC.md` §16。本文件按阶段记录已实现的表。

## 通用约定

- 连接串：`mysql+asyncmy://user:pass@host:3306/db?charset=utf8mb4`（`DATABASE_URL`，启动时校验前缀，报错不输出值）。连接使用 `READ COMMITTED` 隔离级别（行锁读取 + 每条语句新快照，与业务规则的并发设计一致）。
- 所有表 `ENGINE=InnoDB`、`CHARSET=utf8mb4`、`COLLATE=utf8mb4_0900_ai_ci`。
- 主键 UUID（`gitlab_settings` 单例表除外，固定 `id = 1`）。UUID 以 `CHAR(36)` 存储标准带连字符的字符串（ORM 层类型仍为 `uuid.UUID`，见 `app/models/base.py` 的 `UUIDChar`），便于在共用库中直接查询排查，并与审计 `resource_id` 中的字符串形式一致。
- 时间列均为 `DATETIME(6)`，保存 UTC 时间（无时区）。`UTCDateTime` 类型写入前把带时区的时间转换为 UTC，读出时附加 `tzinfo=UTC`，API 返回的时间仍带时区偏移。`created_at` / `updated_at` 由应用生成（MySQL 无 `RETURNING`，不依赖数据库默认值与会话时区）。
- 约束命名规范（`app/models/base.py`）：`pk_<表>`、`uq_<表>_<列>`、`ix_<表>_<列>`、`fk_<表>_<列>_<引用表>`、`ck_<表>_<名称>`。MySQL 中外键与 CHECK 约束名在库内唯一，命名均带表名前缀。
- 枚举以 `VARCHAR + CHECK` 存储（非 MySQL 原生 ENUM），便于后续迁移增加取值。CHECK 约束需要 MySQL ≥ 8.0.16 才会生效。
- 禁止在任何表中保存明文秘密。凭据只保存 AES-256-GCM 密文（`v1.` + base64url(nonce‖ciphertext)，AAD 绑定用途字符串）。
- 迁移：`cd backend && alembic upgrade head`；回退：`alembic downgrade base`（只删除本平台迁移创建的表）。连接串取自 `DATABASE_URL`。
- Alembic 版本表为 `devops_ai_alembic_version`（不是默认的 `alembic_version`），`alembic check` / autogenerate 只比较本平台模型中定义的表，避免与同库其他系统冲突。

## 共用测试库

本地开发与 pytest 直接使用测试环境的同一个 MySQL 库（`DATABASE_URL` 与 `TEST_DATABASE_URL` 相同）：

- pytest 会执行 `alembic downgrade base` → `upgrade head`，并在每个用例前 `DELETE` 本平台 Phase 1 表的数据；不会删除或清空库内其他表。
- 首次迁移前需确认：`SELECT VERSION()` ≥ 8.0.16；若库中已存在同名表（`users`、`projects`、`project_members`、`gitlab_settings`、`audit_logs`）而没有 `devops_ai_alembic_version`，说明这些表属于其他系统，不得迁移或运行 pytest。
- pytest 结束后开发数据（包括管理员）被清空，运行 `scripts/restore-dev-db.ps1` 重新 `upgrade head` 并创建管理员。

## Phase 1（迁移 `0001_phase1_initial`）

### users

| 列 | 类型 | 说明 |
|---|---|---|
| id | char(36) PK | UUID |
| username | varchar(64) `COLLATE utf8mb4_0900_as_ci` | 保留原始大小写；唯一约束 `uq_users_username`。该排序规则不区分大小写、区分重音，因此唯一约束与等值查询均大小写不敏感 |
| password_hash | varchar(255) | Argon2id 哈希 |
| role | varchar(16) | `ADMIN` / `DEVELOPER` / `VIEWER`（`ck_users_user_role`） |
| enabled | tinyint(1) | 默认 `1`；禁用后会话立即失效（每个请求重新加载用户） |
| created_at / updated_at | datetime(6) | UTC |

### projects（Phase 1 最小列）

| 列 | 类型 | 说明 |
|---|---|---|
| id | char(36) PK | UUID |
| gitlab_project_id | bigint | 唯一（`uq_projects_gitlab_project_id`，本版单 GitLab 实例） |
| repository_url | varchar(512) | 规范化后的 HTTPS 仓库地址 |
| name | varchar(255) | |
| description | text 可空 | |
| created_at / updated_at | datetime(6) | UTC |

SPEC §16.1 中的其余列（project_type、build_config、active_iteration_id、readiness_status、blocked_reason、release_baseline_sha、current_production_*、encrypted_webhook_secret）在 Phase 2 迁移中追加。本阶段没有项目 API，表仅用于项目级授权边界（`require_project_access`）。

### project_members

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | char(36) FK → projects.id（ON DELETE CASCADE） | 复合主键 `pk_project_members(project_id, user_id)` |
| user_id | char(36) FK → users.id（ON DELETE CASCADE） | 索引 `ix_project_members_user_id` |
| created_at | datetime(6) | UTC |

授权规则：ADMIN 可访问全部项目；DEVELOPER / VIEWER 仅可访问自己是成员的项目。

### gitlab_settings（单例）

| 列 | 类型 | 说明 |
|---|---|---|
| id | smallint PK | 固定为 1（`ck_gitlab_settings_singleton: id = 1`），保证 PAT 配置仅一条 |
| encrypted_pat | text | PAT 密文，AAD = `gitlab_settings.pat` |
| token_hint | varchar(16) | 脱敏标识：`****` + 末 4 位（Token 不足 8 位时仅 `****`） |
| last_test_at | datetime(6) 可空 | 最近一次对已保存 PAT 的连接测试时间（UTC） |
| last_test_result | varchar(32) 可空 | `SUCCESS` / `INVALID_TOKEN` / `INSUFFICIENT_PERMISSION` / `NETWORK_ERROR` / `TIMEOUT` / `TLS_ERROR` / `UNEXPECTED_RESPONSE` |
| updated_by | char(36) FK → users.id 可空（ON DELETE SET NULL） | |
| updated_at | datetime(6) | 最近一次保存/替换时间（连接测试不改变该值） |

保存/替换 PAT 使用 `INSERT ... ON DUPLICATE KEY UPDATE`，同时清空 `last_test_*`；清除配置时删除该行（行不存在即“未配置”）。GitLab 地址不入库，运行时使用 `GITLAB_BASE_URL`。

### audit_logs

| 列 | 类型 | 说明 |
|---|---|---|
| id | char(36) PK | UUID |
| actor_user_id | char(36) FK → users.id 可空（ON DELETE SET NULL） | 未知用户登录失败、CLI 创建管理员等场景为空 |
| source | varchar(16) | `USER` / `AGENT` / `SYSTEM` / `WEBHOOK` |
| action | varchar(64) | 如 `auth.login`、`user.create`、`user.update`、`gitlab_settings.update`、`gitlab_settings.clear`、`gitlab_settings.test` |
| resource_type | varchar(64) | 如 `user`、`gitlab_settings` |
| resource_id | varchar(128) 可空 | |
| result | varchar(16) | `SUCCESS` / `FAILURE` |
| trace_id | varchar(64) 可空 | 与响应头 `X-Trace-Id` 一致 |
| detail | json | 默认 `JSON_OBJECT()`；非秘密的补充信息（如 token_hint、变更字段、失败原因）；禁止写入密码、PAT 等明文 |
| created_at | datetime(6) | UTC |

索引：`ix_audit_logs_created_at`、`ix_audit_logs_resource(resource_type, resource_id)`、`ix_audit_logs_action`、`ix_audit_logs_actor_user_id`。

## 后续阶段约定

- 正式生产上线成功记录唯一（SPEC §16.2）：使用额外的唯一表（`released_iteration_id` 唯一），在同一事务中写入该行并更新迭代 `RELEASED`，不使用部分唯一索引。

## Phase 2 增量迁移

`0002_phase2_projects` 扩充项目配置，并为既有项目创建四个固定环境记录。新增 `servers`、`environments`、`iterations`、`merge_requests` 和 `webhook_events`。

- 项目行锁串行化同一项目的发布通道分配。`projects(id, active_iteration_id)` 通过复合外键引用 `iterations(project_id, id)`，并由 `(project_id, version)` 唯一约束保护版本。
- `environments` 对项目及环境名唯一，并对环境和分支映射设置数据库约束。
- Webhook 只保留核验所需字段，对业务去重键设置唯一索引。MR 对 `(project_id, gitlab_mr_iid)` 唯一。
- 项目 Webhook Secret 和服务器 SSH 凭据以绑定记录 ID 及用途的 AES-GCM 密文保存。

## Phase 4 增量迁移

`0004_phase4_release` 把 Phase 3 按任务记录的 `deployments` 改为 `deployment_attempts`（每次执行一行），`deployments` 改为部署申请（SPEC §16.1）。迁移为每个既有任务回填一条 DEV 申请，并把 `tasks.deployment_id`、`deployment_attempts.deployment_id` 指向它。

| 表 / 列 | 说明 |
|---|---|
| `deployments` | 部署申请：环境、迭代（运维回滚为空）、产物、候选代次、`operation_type`（NORMAL/ROLLBACK）、状态、预期 Commit、申请人、原因、错误码 |
| `deployment_attempts` | 一次执行：任务、产物、前一产物、远程目标快照、恢复结果；`task_id` 唯一 |
| `tasks.kind`、`tasks.deployment_id` | 任务类型 DEV/PROMOTE/DEPLOY 与所属申请；`tasks.iteration_id` 改为可空 |
| `iterations.candidate_*`、`released_*` | 冻结候选（`candidate_revision` 每次冻结加一）与上线事实 |
| `projects.current_production_artifact_id` | 实际生产产物，与 `current_production_commit_sha` 一起以成功激活为准 |
| `merge_requests.deployment_id` | 平台登记的环境晋级 MR |
| `iteration_validations` | 测试/验收确认，绑定迭代、候选代次、Commit、产物、确认人；失效写 `invalidated_at` |
| `approvals` | 生产上线/回滚审批，`deployment_id` 唯一；CHECK 约束 `approved_by <> requested_by` |
| `released_iterations` | 每个迭代最多一行（主键 `released_iteration_id`），`deployment_id` 唯一；同时记录 Tag 名称与补偿状态 |

部署申请状态：`AWAITING_APPROVAL`、`PENDING`、`WAITING_MERGE`、`DEPLOYING`、`SUCCESS`、`FAILED`、`UNKNOWN`、`REJECTED`、`SUPERSEDED`、`CANCELED`。审批状态：`PENDING`、`APPROVED`、`REJECTED`、`INVALIDATED`，过期由 `expires_at` 判断（默认 24 小时）。
