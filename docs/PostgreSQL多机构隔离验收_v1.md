# PostgreSQL 多机构隔离验收 v1

## 目的

这项验收用于证明客户、任务、客户导入、知识导入、通知、机构知识和知识使用记录不会跨机构显示或写入。日常自动测试使用 SQLite；正式接入第二家机构前，还需要在真实 PostgreSQL 上执行同一份业务隔离合同。

## 安全边界

- 只能使用专门创建的测试数据库，数据库名称必须以 `_isolation_test` 结尾。
- 不允许填写正式数据库地址，程序会主动拒绝常规数据库名称。
- 每次执行只创建一个随机命名的临时 schema，结束后只删除这个临时 schema。
- 测试不会读取或修改正式业务表，也不会把数据库密码写入日志或 Git。

## 服务器准备

由服务器维护人员创建独立测试数据库，例如：

```text
edu_ai_isolation_test
```

在服务器 PowerShell 中临时设置连接信息并执行：

```powershell
$env:POSTGRES_ISOLATION_TEST_DATABASE_URL="postgresql+psycopg://测试用户:密码@127.0.0.1:5432/edu_ai_isolation_test"
.\.venv\Scripts\python.exe -m unittest tests.test_postgresql_workspace_isolation -v
Remove-Item Env:POSTGRES_ISOLATION_TEST_DATABASE_URL
```

通过标准：安全校验测试通过，真实 PostgreSQL 验收测试显示 `ok`，没有 `FAILED` 或 `ERROR`。

## 当前状态

- 本地双机构业务隔离合同已纳入日常回归。
- PostgreSQL DDL 编译检查已存在。
- 真实 PostgreSQL 验收命令已准备，但当前开发电脑没有独立 PostgreSQL 测试库，因此等待服务器环境执行。
