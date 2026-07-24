# PostgreSQL 备份与恢复 v1

## 当前状态

项目已具备 PostgreSQL 备份、离线校验和空库恢复命令。当前开发电脑未安装 `pg_dump` 和 `pg_restore`，也未连接真实 PostgreSQL，因此本轮只完成代码、模拟验收和安全规则；实际恢复演练需在部署平台和数据库确定后进行。

## 工具要求

- 部署服务器安装 PostgreSQL 客户端工具，并确保 `pg_dump`、`pg_restore` 已加入 `PATH`。
- 客户端主版本建议与数据库服务器一致；至少不能低于服务器主版本。
- `DATABASE_URL` 通过服务器环境变量或密钥管理配置，不写入 Git、文档或命令参数。
- 备份目录默认是 `backups/postgresql`，已被 Git 忽略。

## 创建备份

确认当前 `DATABASE_URL` 指向正式 PostgreSQL 后运行：

```powershell
.\.venv\Scripts\python.exe -m app.scripts.backup_postgresql
```

可指定独立挂载的备份目录：

```powershell
.\.venv\Scripts\python.exe -m app.scripts.backup_postgresql `
  --output-dir "D:\secure-backups\edu-ai"
```

每次成功备份会产生：

- `.dump`：PostgreSQL custom 格式备份。
- `.dump.manifest.json`：创建时间、来源服务器、数据库名、文件大小、SHA-256、工具版本和可恢复对象数量。

数据库密码通过 `PGPASSWORD` 子进程环境变量传递，不进入命令行、文件名或校验清单。

## 离线校验

```powershell
.\.venv\Scripts\python.exe -m app.scripts.verify_postgresql_backup `
  --backup ".\backups\postgresql\edu_ai_postgresql_时间.dump"
```

校验内容：

- 备份文件与清单是否同时存在。
- 文件名、大小和 SHA-256 是否一致。
- `pg_restore --list` 能否读取备份。
- 可恢复对象数量是否与创建时一致。

只有“备份命令成功”不等于可恢复，正式环境应定期执行离线校验和空库恢复演练。

## 恢复到独立空库

恢复目标必须是单独创建的空 PostgreSQL 数据库，不能是当前运行数据库。连接地址通过 `RESTORE_DATABASE_URL` 环境变量提供，再运行：

```powershell
.\.venv\Scripts\python.exe -m app.scripts.restore_postgresql_backup `
  --backup ".\backups\postgresql\edu_ai_postgresql_时间.dump" `
  --confirm RESTORE-INTO-EMPTY-POSTGRESQL
```

系统会依次执行：

1. 离线校验备份和清单。
2. 确认恢复目标不是当前运行数据库。
3. 连接目标库并确认不存在任何数据表。
4. 使用 `pg_restore --single-transaction --exit-on-error` 恢复。
5. 再次检查目标库已生成数据表。

任一检查失败都会停止。目标库中存在任何表时不会清理、覆盖或继续恢复。

## 正式上线后仍需配置

- 服务器定时任务，每日自动创建备份。
- 备份保留周期和容量上限。
- 至少一份不同服务器或对象存储的异地副本。
- 备份失败、校验失败和连续未生成备份的告警。
- 定期恢复到临时空库，并记录恢复耗时和检查结果。

这些内容依赖最终部署平台、数据库供应商和告警渠道，待平台确定后逐项配置。
