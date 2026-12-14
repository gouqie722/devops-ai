# API 约定

完整接口清单见 `SPEC.md` §17。本文件记录已实现接口的具体契约，按阶段追加。前后端以本文件为对接依据。

## 通用约定

- 前缀 `/api/v1`，JSON 请求/响应，时间为 UTC ISO 8601（带 `Z` 或 `+00:00`）。
- 每个响应带 `X-Trace-Id` 头；请求若携带 `X-Trace-Id`（仅允许 `[A-Za-z0-9-]{1,64}`）则沿用，否则服务端生成。
- 错误响应：

  ```json
  {"code": "INVALID_CREDENTIALS", "message": "用户名或密码错误", "trace_id": "..."}
  ```

  参数校验失败为 `422`，`code=VALIDATION_ERROR`，附加 `details: [{"loc": [...], "msg": "..."}]`。不暴露堆栈、SQL、连接字符串或秘密。未处理异常统一 `500 INTERNAL_ERROR`。

  | HTTP | 场景 |
  |---|---|
  | 401 | `AUTH_REQUIRED`（未登录/会话过期）、`INVALID_CREDENTIALS` |
  | 403 | `FORBIDDEN`（角色或项目无权限）、`CSRF_FAILED` |
  | 404 | `NOT_FOUND` |
  | 409 | 状态冲突，如 `USERNAME_EXISTS`、`LAST_ADMIN`、`GITLAB_NOT_CONFIGURED` |
  | 422 | `VALIDATION_ERROR` |

- 分页：`?page=1&page_size=20`（`page_size` ≤ 100），响应 `{"items": [...], "total": 0, "page": 1, "page_size": 20}`。

### 会话与 CSRF

- 登录成功后设置两个 Cookie（`Path=/`，`SameSite=Lax`，`APP_ENV=production` 时加 `Secure`）：
  - `devops_session`：HttpOnly，服务端签名的短期会话令牌（默认 8 小时，`SESSION_TTL_SECONDS` 可调）。
  - `devops_csrf`：非 HttpOnly，随机值，供前端读取。
- 除 `POST /auth/login` 外，所有 `POST/PUT/PATCH/DELETE` 请求必须带请求头 `X-CSRF-Token`，值等于 `devops_csrf` Cookie，否则 `403 CSRF_FAILED`。
- 每个请求服务端重新加载用户，用户被禁用或不存在立即返回 `401 AUTH_REQUIRED`。
- 前端通过同源 `/api` 访问（开发时 Vite 代理，部署时 Nginx 反代），`fetch` 使用 `credentials: "same-origin"`。

### 角色

`ADMIN`、`DEVELOPER`、`VIEWER`。权限矩阵见 SPEC §15。

## Phase 1 接口

### 健康检查（无需登录）

`GET /health/live` → `200 {"status": "ok"}`（不检查依赖）

`GET /health` → 检查 MySQL（`SELECT 1`）与 Redis（`PING`），各自有短超时：

```json
{"status": "ok", "components": {"database": "ok", "redis": "ok"}, "version": "0.1.0"}
```

任一依赖失败：`503`，`status="degraded"`，对应组件为 `"error"`。不返回错误详情。

### 认证

`POST /auth/login`

```json
// 请求
{"username": "admin", "password": "********"}
// 200 响应
{"user": {"id": "uuid", "username": "admin", "role": "ADMIN", "enabled": true, "created_at": "...", "updated_at": "..."}}
```

用户不存在、密码错误、用户禁用统一返回 `401 INVALID_CREDENTIALS`。

`POST /auth/logout` → `204`，清除两个 Cookie。

`GET /auth/me` → `200 User`（结构同上 `user`）。

### 用户管理（仅 ADMIN）

`GET /users?page=&page_size=` → 分页 `User` 列表。

`POST /users` → `201 User`

```json
{"username": "alice", "password": "至少 8 位，最长 128", "role": "DEVELOPER"}
```

- `username`：3–64 位，`[A-Za-z0-9_.-]`，大小写不敏感唯一 → 冲突 `409 USERNAME_EXISTS`。

`PUT /users/{id}` → `200 User`，所有字段可选：

```json
{"role": "VIEWER", "enabled": false, "password": "新密码"}
```

- 不能修改为使系统没有任何启用的 ADMIN → `409 LAST_ADMIN`。
- 管理员不能禁用自己或降低自己的角色 → `409 CANNOT_MODIFY_SELF`。

### GitLab 设置（仅 ADMIN）

`GitLabSettings` 结构：

```json
{
  "base_url": "https://gitlab.example.com",
  "configured": true,
  "token_hint": "****abcd",
  "last_test_at": "2026-01-01T00:00:00Z",
  "last_test_result": "SUCCESS",
  "updated_by": "admin",
  "updated_at": "2026-01-01T00:00:00Z"
}
```

- `base_url` 来自服务端环境变量 `GITLAB_BASE_URL`，只读。
- 未配置时 `configured=false`，其余可空字段为 `null`。
- `last_test_result` 取值：`SUCCESS`、`INVALID_TOKEN`、`INSUFFICIENT_PERMISSION`、`NETWORK_ERROR`、`TIMEOUT`、`TLS_ERROR`、`UNEXPECTED_RESPONSE`，或 `null`。
- 任何响应都不包含明文 PAT。

`GET /settings/gitlab` → `200 GitLabSettings`

`PUT /settings/gitlab` → `200 GitLabSettings`

```json
{"token": "glpat-xxxxxxxx"}
```

- 去除首尾空白后长度 8–512，不得包含空白字符，否则 `422`。
- 保存（或替换）后清空 `last_test_at` / `last_test_result`，不自动测试。写审计 `gitlab_settings.update`（不含 Token）。

`POST /settings/gitlab/test` → `200`

```json
// 请求（token 可省略：省略时测试已保存的 PAT）
{"token": "glpat-xxxxxxxx"}
// 响应
{"success": true, "result": "SUCCESS", "message": "连接成功", "gitlab_username": "devops-bot", "tested_at": "..."}
```

- 后端调用 `GET {GITLAB_BASE_URL}/api/v4/user`，Header `PRIVATE-TOKEN`，不跟随重定向，校验 TLS，超时 10 秒。
- 结果映射：200 且返回 JSON 用户 → `SUCCESS`；401 → `INVALID_TOKEN`；403 → `INSUFFICIENT_PERMISSION`；TLS 错误 → `TLS_ERROR`；超时 → `TIMEOUT`；连接错误 → `NETWORK_ERROR`；3xx 或其他状态/非法响应 → `UNEXPECTED_RESPONSE`。
- 测试失败也返回 `200`，`success=false`。只有测试已保存的 PAT 时才更新 `last_test_at` / `last_test_result`。
- 未提供 token 且未配置 → `409 GITLAB_NOT_CONFIGURED`。
- 身份验证成功不代表具备合并或 Webhook 权限（提示文案需说明）。

`DELETE /settings/gitlab` → `204`（未配置时同样 `204`）。写审计 `gitlab_settings.clear`。说明：任务表在 Phase 3 引入，届时增加“存在关联在途任务时拒绝清除”的检查。

## Phase 2 项目与迭代

- `GET /projects` 按成员关系分页过滤，管理员可见所有项目。`POST /projects` 由管理员提交 `repository_url`，使用单一 PAT 导入并创建四环境记录。同仓库重复导入返回 `PROJECT_ALREADY_IMPORTED`。
- `GET /projects/{id}` 返回仓库元数据、构建模板、最近一次仓库检查、基线和通道占用。`GET /projects/{id}/branches` 查询实际 HEAD。管理员可通过 `PUT /projects/{id}` 保存 `project_type` 与 `build_config`。
- `POST /projects/{id}/initialize` 可提交空对象复核，或提交 `confirm: true` 以及 `create_missing_branches`、`configure_webhook`。初次确认基线时同时提交 `baseline_sha` 和 `baseline_mode`（`NEW_PROJECT` 或 `VERIFIED_PRODUCTION`）。分支保护及合并方法由 GitLab 管理员在 GitLab 设置。
- `GET/POST /projects/{id}/members` 查询成员或添加 `user_id`，`DELETE /projects/{id}/members/{user_id}` 移除成员。写入成功返回 204。成员管理限管理员。
- `GET /projects/{id}/environments` 查询固定环境。`PUT /environments/{id}` 由管理员保存 `server_id`、`deploy_path`、`runtime_config` 与 `health_url`。动态应用配置需包含运行入口、端口和 systemd 服务。
- `GET/POST /servers`、`PUT /servers/{id}` 和 `POST /servers/{id}/test` 限管理员。测试成功返回 204。新增要求 `private_key`，更新可留空保留原凭据。响应仅提供连接元数据和主机指纹。
- `GET/POST /projects/{id}/iterations` 分页查询或创建迭代。FIX 必填 `source_iteration_id` 与 `fix_reason`，原迭代须属于同一项目且已上线。`GET /iterations/{id}` 查询详情及 `allowed_actions`，`POST /iterations/{id}/activate` 原子申请发布通道。
- `POST /webhooks/gitlab/{project_id}` 使用项目独立的 `X-Gitlab-Token` 校验。接收固定环境的 MR 和 Push 事件，校验后去重入库并返回 202。MR 详情通过 `GET /merge-requests/{id}` 查询。

## Phase 3 API

管理员通过 `GET /gitlab/groups` 查询可见群组，通过 `POST /gitlab/groups` 创建群组或子群组，通过 `POST /gitlab/projects` 创建仓库。创建仓库成功后尝试导入，`project` 为空时通过 `repository_url` 继续导入，`import_error` 给出原因。

- `POST /iterations/{id}/deployments` 创建同一迭代当前已经核验的 DEV HEAD 部署，返回 HTTP 202 和任务。
- `GET /tasks` 提供分页任务列表，可用 `project_id` 筛选。`GET /tasks/{id}` 返回任务、构建步骤及部署状态。`POST /tasks/{id}/cancel` 请求在安全检查点取消。
- `GET /tasks/{id}/logs?offset=0` 按字节偏移读取任务输出。`GET /tasks/{id}/events` 提供 SSE，客户端可使用 `Last-Event-ID` 接着读取。输出和状态分别以 `task.log` 和 `task.status` 事件发送。
- `GET /projects/{id}/builds`、`GET /builds/{id}`、`GET /projects/{id}/artifacts`、`GET /artifacts/{id}` 用于查询构建和产物记录。所有读取按项目成员权限限制。
