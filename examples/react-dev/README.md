# React DEV 部署示例

将本目录作为独立的测试 GitLab 仓库内容，导入平台并配置 DEV 环境。项目使用 `node:22`、`npm install` 和 `npm run build`，输出目录为 `dist`。目标主机的静态站点根目录指向部署目录下的 `current` 符号链接，健康检查地址指向该站点。

准备固定分支、保护规则、Fast-forward 合并、初始基线和 Webhook。在 GitLab 的项目设置中停用原生 CI/CD。启用一个开发中迭代后，可手动部署已核验的 dev HEAD。自动部署时，在提交信息中添加独立一行 `[deploy dev]`，然后发起 MR 并合并到 dev。
