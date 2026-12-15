# Java 部署示例

只用 JDK 自带 `com.sun.net.httpserver` 的最小 HTTP 服务：`GET /health` 返回 `200 {"status":"ok"}`。监听地址由 `HOST`（默认 `127.0.0.1`）和 `PORT`（默认 `8080`）指定。将本目录作为独立的测试 GitLab 仓库内容导入平台。

## 推荐构建配置

仓库根目录有 `pom.xml`，平台识别为 `JAVA`，推荐：

| 字段 | 值 |
|---|---|
| image | `maven:3-eclipse-temurin-21` |
| build_command | `mvn -B package && mkdir -p devops-dist && cp target/*.jar devops-dist/app.jar` |
| artifact_path | `devops-dist` |

产物目录只含 `app.jar`。Gradle 项目（`build.gradle`/`build.gradle.kts`）推荐 `gradle:8-jdk21`，构建命令把 `build/libs` 下非 `-plain` 的 jar 复制为 `devops-dist/app.jar`。

## 环境配置

| 字段 | 值 |
|---|---|
| adapter | `JAVA` |
| entrypoint | `app.jar` |
| port | `8103` |
| service_name | `example-java-dev.service` |
| health_url | `http://<host>:8103/health` |
| deploy_path | `/opt/apps/example-java/dev` |

## 目标机前置条件

- 预装 Java 21 运行时，路径 `/usr/bin/java`，否则修改 unit 的 `ExecStart`。
- 安装 `deploy/example-java-dev.service` 到 `/etc/systemd/system/` 并 `systemctl daemon-reload`；可选使用 `deploy/nginx.conf` 反代到 `127.0.0.1:8103`。
- unit 设置 `HOST=0.0.0.0`。健康检查由平台 Worker 直接请求 `health_url`（不经 SSH），目标机 `8103` 端口须对平台 Worker 可达（防火墙放行）。
- 部署用户须能执行 `systemctl restart -- example-java-dev.service`。平台不加 sudo，可用只限定到该 unit 的 polkit 规则授权。
- 平台不自动安装运行时。

## 本地验证

```sh
mvn -B package
PORT=8103 java -jar target/devops-ai-example-java-0.1.0.jar
```

## 验证状态

本地用 `javac` + `jar` 编译并以 `java -jar` 启动、请求 `/health` 已验证。`mvn package`、真实 Docker 构建、systemd 重启与 SSH 部署未验证。
