# Python 部署示例

只用标准库的最小 HTTP 服务：`GET /health` 返回 `200 {"status":"ok"}`，`GET /` 返回文本。监听地址由 `HOST`（默认 `127.0.0.1`）和 `PORT`（默认 `8000`）指定。将本目录作为独立的测试 GitLab 仓库内容导入平台。

## 推荐构建配置

仓库根目录有 `pyproject.toml`，平台识别为 `PYTHON`，推荐：

| 字段 | 值 |
|---|---|
| image | `python:3.15` |
| install_command | `python -m pip wheel --wheel-dir wheelhouse .` |
| build_command | `python -m compileall -q .` |
| artifact_path | `.` |

构建在容器内把项目及其依赖打成 wheel 放进 `wheelhouse/`，产物为整个工作目录。

## 环境配置

| 字段 | 值 |
|---|---|
| adapter | `PYTHON` |
| entrypoint | `example_app` |
| port | `8101` |
| service_name | `example-python-dev.service` |
| health_url | `http://<host>:8101/health` |
| deploy_path | `/opt/apps/example-python/dev` |

部署时平台在激活前执行 Prepare 步骤：在 `releases/<artifact_id>/.venv` 创建虚拟环境，并用 `pip install --no-index --no-deps` 只安装产物内 `wheelhouse/` 的 wheel，不访问外网。完成后写入 `.devops-prepared` 标记，重复部署同一产物时跳过。Prepare 失败时错误码为 `RELEASE_PREPARE_FAILED`，`current` 不受影响。

## 目标机前置条件

- 预装 `python3`（含 `venv` 模块，Debian/Ubuntu 需 `python3-venv`），版本须与构建镜像兼容（纯 Python wheel 一般无此问题；含扩展模块的依赖须与构建镜像的 Python 主次版本一致）。
- 安装 `deploy/example-python-dev.service` 到 `/etc/systemd/system/` 并 `systemctl daemon-reload`；可选使用 `deploy/nginx.conf` 反代到 `127.0.0.1:8101`。
- unit 设置 `HOST=0.0.0.0`。健康检查由平台 Worker 直接请求 `health_url`（不经 SSH），目标机 `8101` 端口须对平台 Worker 可达（防火墙放行）。
- 部署用户须能执行 `systemctl restart -- example-python-dev.service`。平台不加 sudo，可用只限定到该 unit 的 polkit 规则授权。
- 平台不自动安装运行时。

## 本地验证

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src PORT=8101 python -m example_app
```

## 验证状态

本地单元测试已运行。真实 Docker 构建、目标机 venv 创建、systemd 重启与 SSH 部署未验证。
