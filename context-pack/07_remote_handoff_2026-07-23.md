# GitHub 远端接管记录（2026-07-23）

本文件用于当前电脑清理本地项目后，让其他设备只依靠 GitHub 安全接管。它优先于 `06_new_computer_handoff_manual.md` 中较早的 Windows 整包迁移说明。

## 1. 唯一代码来源

```text
https://github.com/libolin1232-droid/edu-ai-consultant.git
默认分支：main
```

接管后先确认：

```bash
git status --short --branch
git log --oneline -8
```

远端最新记录应包含提交说明 `Add remote device handoff record`。紧邻它之前的业务基线提交是：

```text
427367a Close appointment recovery tracking loop
1b7ffb1 Complete knowledge adoption loop
b80fbdc Complete manager task feedback loop
3e5e4b2 Close data quality remediation loop
c41cd96 Clarify manager outcome metrics
```

如果缺少这些提交，不要继续开发，应先检查当前分支和远端是否为上述仓库的 `main`。

## 2. 本轮已经完成的业务闭环

- 数据质量整改：问题可以直达跟进工作台；补充合规记录后，咨询师复盘、主管看板和能力信号同步清零。
- 主管任务反馈：主管下发、咨询师必填执行结果、任务退出、主管台账回看和能力信号已联通。
- 知识应用：知识审核发布、客户匹配、复制/采纳、个人复盘和主管统计已联通。
- 邀约挽回：两条虚构邀约挽回完成后，任务中心显示 0，主管进度显示待处理 0、已完成 2，能力信号同步消失。
- 修复主管看板仍使用旧挽回任务编号的问题；重复爽约或改期会生成新版本任务，旧处理结果不会误套到新异常。
- 自动化回归基线为 61 项，全部通过。

详细过程继续阅读：

```text
context-pack/02_current_progress.md
context-pack/03_next_plan.md
dev-logs/2026-07-23_开发日志.md
```

## 3. 不在 GitHub 中的本地状态

以下内容被有意排除，不能从远端恢复：

```text
local.db
.env
.env.local
.venv/
backups/
context-pack/source-materials/*
```

清理前的 `local.db` 仅用于本机页面验收，包含 4 个演示账号、9 位本地客户、11 条跟进、6 条邀约、2 条邀约挽回处理、1 条主管任务和 38 条知识。它还包含一条可能由用户手工创建的记录，所以绝对不要提交到 GitHub。

业务规则和虚构客户场景已经保存在代码、文档及自动化测试中；新设备不会继承相同的页面演示数据，需要重新建库。

## 4. 新设备接管步骤

### macOS/Linux

```bash
git clone https://github.com/libolin1232-droid/edu-ai-consultant.git
cd edu-ai-consultant
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app.scripts.create_tables
.venv/bin/python -m app.scripts.seed_demo_data
.venv/bin/python -m app.scripts.seed_knowledge_data
./run_tests.sh
./start_dev.sh
```

### Windows PowerShell

```powershell
git clone https://github.com/libolin1232-droid/edu-ai-consultant.git
cd edu-ai-consultant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.scripts.create_tables
.\.venv\Scripts\python.exe -m app.scripts.seed_demo_data
.\.venv\Scripts\python.exe -m app.scripts.seed_knowledge_data
.\run_tests.cmd
.\start_dev.ps1
```

启动后访问：

```text
http://127.0.0.1:8000/demo
```

## 5. 演示账号

| 角色 | 手机号 | 密码 |
|---|---|---|
| 咨询师 | `13800000000` | `demo123456` |
| 主管 | `13800000001` | `manager123456` |
| 校长 | `13800000002` | `principal123456` |
| 管理员 | `13800000003` | `admin123456` |

## 6. 新 Codex 接管顺序

请先让新设备上的 Codex 阅读：

1. `AGENTS.md`
2. `context-pack/07_remote_handoff_2026-07-23.md`
3. `context-pack/README.md`
4. `context-pack/01_project_snapshot.md`
5. `context-pack/02_current_progress.md`
6. `context-pack/03_next_plan.md`
7. `context-pack/04_new_chat_prompt.md`
8. `README.md`

然后检查 Git 和测试：

```bash
git status --short --branch
git log --oneline -8
./run_tests.sh
```

Windows 使用 `run_tests.cmd`。接管基线应为工作区干净、`main` 与 `origin/main` 同步、61 项测试通过。

## 7. 下一步开发顺序

1. 如果能取得旧设备的真实数据库，只使用脱敏样本复验真实客户；不要提交数据库或真实客户数据。
2. 没有真实数据库时，继续执行代码治理与稳定性维护，只修复流程阻断、跨模块不一致和容易造成业务误解的问题。
3. 客户导入 AI 语义分析等待模型供应商、部署区域、费用上限和 API 密钥确认。
4. 知识库增强等待机构最新版 DOCX/学科资料。
5. 正式部署等待生产数据库、飞书正式组织配置和数据权限方案。

不要在外部条件未确认时擅自接入正式模型、上传客户数据或改变现有确定性阶段/任务/邀约规则。

## 8. 每次多设备开发的收工要求

```bash
git status --short
git diff --check
git add <本轮文件>
git commit -m "清晰说明"
git push origin main
```

推送后必须再次确认 `main` 与 `origin/main` 同步。不要仅凭 GitHub Desktop 显示“没有更改”判断是否已上传；“没有更改”只表示没有未提交文件。

