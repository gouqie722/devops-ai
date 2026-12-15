# Node 部署示例

只用 `node:http` 的最小 HTTP 服务：`GET /health` 返回 `200 {"status":"ok"}`。监听地址由 `HOST`（默认 `127.0.0.1`）和 `PORT`（默认 `3000`）指定。将本目录作为独立的测试 GitLab 仓库内容导入平台。

## 推荐构建配置

仓库根目录有 `package.json` 和 `package-lock.json`、没有 `index.html`/`vite.config.*`，平台识别为 `NODE`，推荐：

| 字段 | 值 |
|---|---|
| image | `node:22` |
| install_command | `npm ci` |
| build_command | `npm run build --if-present && npm prune --omit=dev && rm -rf node_modules/.bin` |
| artifact_path | `.` |

`npm prune --omit=dev` 只保留生产依赖；删除 `node_modules/.bin` 是因为平台归档时拒绝符号链接（`UNSAFE_ARTIFACT_ENTRY`）。本示例没有依赖，`build` 脚本只做语法检查。

## 环境配置

| 字段 | 值 |
|---|---|
| adapter | `NODE` |
| entrypoint | `server.js` |
| port | `8102` |
| service_name | `example-node-dev.service` |
| health_url | `http://<host>:8102/health` |
| deploy_path | `/opt/apps/example-node/dev` |

## 目标机前置条件

- 预装 Node.js（≥ 20，建议与构建镜像同为 22），路径 `/usr/bin/node`，否则修改 unit 的 `ExecStart`。
- 安装 `deploy/example-node-dev.service` 到 `/etc/systemd/system/` 并 `systemctl daemon-reload`；可选使用 `deploy/nginx.conf` 反代到 `127.0.0.1:8102`。
- unit 设置 `HOST=0.0.0.0`。健康检查由平台 Worker 直接请求 `health_url`（不经 SSH），目标机 `8102` 端口须对平台 Worker 可达（防火墙放行）。
- 部署用户须能执行 `systemctl restart -- example-node-dev.service`。平台不加 sudo，可用只限定到该 unit 的 polkit 规则授权。
- 平台不自动安装运行时。

## 本地验证

```sh
node --check server.js
node --test
PORT=8102 node server.js
```

## 验证状态

本地语法检查与 `node --test` 已运行。真实 Docker 构建、systemd 重启与 SSH 部署未验证。
