# 部署文件入口

## 当前首发方案

约 5 人、单机构、中国大陆首发时使用：

- `docker-compose.single-server.example.yml`
- `single-server.env.example`
- `../docs/大陆小团队单服务器上线手册_v1.md`

该方案在同一台轻量服务器运行应用和 PostgreSQL，但使用独立容器和持久化卷。以后迁移到托管 PostgreSQL 时不需要改业务代码，只需替换 `DATABASE_URL` 并切换到通用 Compose。

## 后续升级方案

应用与托管 PostgreSQL 分开部署时使用：

- `docker-compose.production.example.yml`
- `production.env.example`
- `../docs/容器部署准备_v1.md`

真实 `.env`、数据库文件和备份均不得提交到 Git。
