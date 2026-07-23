# 新电脑无损接管操作手册

生成日期：2026-07-12

> 历史说明：本手册记录的是 2026-07-12 Windows 电脑整包迁移方案，部分提交号和下一步计划已经过期。2026-07-23 以后如果只依靠 GitHub 跨设备接管，请优先执行 `07_remote_handoff_2026-07-23.md`，并以 `git log`、`02_current_progress.md` 和 `03_next_plan.md` 为准。

本文件用于把 `教培咨询师 AI 转化助手` 从当前电脑迁移到新电脑，并让新电脑上的 Codex 能够尽量无损接管项目上下文、环境、进度和下一步开发方向。

## 1. 一句话结论

最稳妥的迁移方式是：

```text
把整个 D:\教培ai项目 文件夹原样复制到新电脑，并优先保持新电脑上的目录仍为 D:\教培ai项目。
```

不要只复制 `app` 代码目录。这个项目的上下文大量保存在 `AGENTS.md`、`context-pack`、`dev-logs`、`docs` 和 `standards` 中；这些文件对新 Codex 接管非常关键。

## 2. 必须一起带走的内容

请整包复制：

```text
D:\教培ai项目
```

重点确认以下内容没有遗漏：

```text
AGENTS.md
README.md
start_dev.ps1
requirements.txt
app\
docs\
standards\
context-pack\
dev-logs\
task_plan.md
progress.md
findings.md
local.db
.git\
.env.example
```

如果当前目录里存在 `.env` 或 `.env.local`，也要备份到新电脑，但不要上传到公开仓库或公开网盘，因为里面可能放密钥、数据库地址或 Token。

如果只靠 Git 远程仓库迁移，通常不会带走以下本地文件：

```text
local.db
.env
.venv
context-pack/source-materials/*
```

所以本次换电脑既然会整包复制，就可以把这些本地状态也带过去。后续正式多设备同步时，再用私有 Git 仓库管理代码和文档，用手动备份管理本地数据库和密钥。

## 3. 新电脑建议安装的环境

### 必装

1. Windows 10/11。
2. Git。
3. Python 3.10.x，当前旧电脑使用的是 Python 3.10.11。
4. Codex Desktop。
5. PowerShell，Windows 自带即可。

### 可选但推荐

1. VS Code 或其他代码编辑器。
2. Node.js，用于检查前端静态 JS，例如 `node --check app\web\static\customer_pool.js`。当前项目运行本身不依赖 Node。
3. Chrome 或 Edge，用于本地页面演示。

## 4. 新电脑上的 Codex Skill

当前旧电脑已安装：

```text
C:\Users\DELL\.codex\skills\book-to-skill
```

用途：

- 把 PDF、DOCX、Markdown、网页、TXT 等资料整理成结构化知识。
- 适合前期处理学科资料、SOP、话术、学校信息。
- 不建议直接作为产品线上知识库；产品内知识库仍然由本项目自己的数据库、接口和后台页面承载。

新电脑建议二选一：

1. 把旧电脑的 `C:\Users\DELL\.codex\skills\book-to-skill` 复制到新电脑当前用户的 `.codex\skills\book-to-skill`。
2. 如果新 Codex 支持安装技能，则重新安装 `book-to-skill`。

安装或复制 Skill 后，通常需要重启 Codex，技能列表才会刷新。

当前继续开发项目本身不强依赖该 Skill；只有在继续整理外部学科资料、话术资料、学校资料时才需要它。

## 5. 新电脑首次启动步骤

建议优先把项目放回同一路径：

```powershell
cd D:\教培ai项目
```

先检查 Git 状态：

```powershell
git status --short
git log --oneline -5
```

当前旧电脑的最新 Git 提交实际为：

```text
da2c3fa Add knowledge base seed data
```

注意：部分旧 context 文档里写过最近提交 `12000f0 Add objection-based suggestion rule engine`，那是较早记录，不是当前 Git 实际最新提交。新 Codex 应以 `git log --oneline -5` 为准。

## 6. Python 环境重建建议

虽然整包复制会带上 `.venv`，但虚拟环境经常和电脑路径、Python 安装位置绑定。新电脑上如果启动报错，建议重建 `.venv`。

推荐流程：

```powershell
cd D:\教培ai项目
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果新电脑没有把 Python 加到 PATH，可以用实际 Python 路径替换 `python`，例如：

```powershell
C:\Python310\python.exe -m venv .venv
```

## 7. 数据库和配置

项目默认配置在：

```text
app\core\config.py
```

默认数据库是：

```text
sqlite:///./local.db
```

因此如果项目根目录里的 `local.db` 已经一起复制过去，新电脑通常可以直接保留当前演示数据。

如果没有复制 `local.db`，可重新建表和生成演示数据：

```powershell
.\.venv\Scripts\python.exe -m app.scripts.create_tables
.\.venv\Scripts\python.exe -m app.scripts.seed_demo_data
.\.venv\Scripts\python.exe -m app.scripts.seed_knowledge_data
```

注意 `.env.example` 中示例数据库地址是 PostgreSQL：

```text
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/edu_ai_assistant
```

如果新电脑没有 PostgreSQL，不要直接照抄这个 `DATABASE_URL`。本地演示建议 `.env` 里不写 `DATABASE_URL`，或者明确写：

```text
DATABASE_URL=sqlite:///./local.db
```

## 8. 启动服务

```powershell
cd D:\教培ai项目
.\start_dev.ps1
```

`start_dev.ps1` 当前内容是：

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

启动成功后访问：

```text
http://127.0.0.1:8000/demo
```

如果 8000 端口被占用，可以先停止旧进程，或临时手动换端口启动：

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
```

## 9. 新电脑首次验证清单

启动前先做编译检查：

```powershell
.\.venv\Scripts\python.exe -m compileall app
```

启动服务后验证关键页面：

```text
http://127.0.0.1:8000/health
http://127.0.0.1:8000/demo
http://127.0.0.1:8000/customer-pool
http://127.0.0.1:8000/followup-workbench
http://127.0.0.1:8000/followup-calendar
http://127.0.0.1:8000/task-center
http://127.0.0.1:8000/knowledge-admin
http://127.0.0.1:8000/manager-dashboard
```

如需命令行快速测接口，可先登录获取 Token，再测试客户、知识库、任务接口。一般继续开发前，只要页面能打开、登录正常、客户列表和知识库有数据，就可以接着做。

## 10. 演示账号

| 角色 | 手机号 | 密码 | 用途 |
|---|---|---|---|
| 咨询师 | `13800000000` | `demo123456` | 普通咨询师工作台、客户池、跟进、任务中心 |
| 主管 | `13800000001` | `manager123456` | 主管看板、团队任务、用户列表 |
| 校长 | `13800000002` | `principal123456` | 校区经营视角预留 |
| 管理员 | `13800000003` | `admin123456` | 系统管理视角预留 |

本地飞书模拟绑定：

| 角色 | `feishu_open_id` | `feishu_union_id` |
|---|---|---|
| 咨询师 | `ou_demo_consultant` | `on_demo_consultant` |
| 主管 | `ou_demo_manager` | `on_demo_manager` |
| 校长 | `ou_demo_principal` | `on_demo_principal` |
| 管理员 | `ou_demo_admin` | `on_demo_admin` |

当前飞书只做了本地预备接口，真实飞书开放平台接入还没有开始。

## 11. 新 Codex 接管时必须先读的文件

请让新电脑上的 Codex 按这个顺序读：

```text
D:\教培ai项目\AGENTS.md
D:\教培ai项目\context-pack\README.md
D:\教培ai项目\context-pack\01_project_snapshot.md
D:\教培ai项目\context-pack\02_current_progress.md
D:\教培ai项目\context-pack\03_next_plan.md
D:\教培ai项目\context-pack\04_new_chat_prompt.md
D:\教培ai项目\context-pack\05_knowledge_base_plan.md
D:\教培ai项目\context-pack\06_new_computer_handoff_manual.md
D:\教培ai项目\README.md
D:\教培ai项目\standards\多设备同步开发规范_v1.md
```

然后再根据具体任务读取 `docs`、`standards` 和代码。

如果 PowerShell 读取中文文档时出现乱码，应使用：

```powershell
Get-Content -Raw -Encoding UTF8 文件路径
```

## 12. 可以直接发给新 Codex 的提示词

新电脑打开 Codex 后，可以直接发送下面这段：

```text
请先阅读 D:\教培ai项目\AGENTS.md，然后按顺序阅读 D:\教培ai项目\context-pack 里的 README.md、01_project_snapshot.md、02_current_progress.md、03_next_plan.md、04_new_chat_prompt.md、05_knowledge_base_plan.md、06_new_computer_handoff_manual.md。

这是一个 K12 教培咨询师 AI 转化助手项目。用户不是程序员，请用通俗中文沟通，能直接推进开发时不要只停留在建议。

请先执行 git status --short 和 git log --oneline -5，确认当前工作区状态。注意不要 git reset，不要覆盖已有未提交改动。

随后检查 Python 环境、local.db、requirements.txt 和 start_dev.ps1，尝试运行 .\.venv\Scripts\python.exe -m compileall app，并启动 .\start_dev.ps1 验证 http://127.0.0.1:8000/demo。

当前继续开发方向以 context-pack/03_next_plan.md 为准：优先继续梳理“全部客户”的宏观 AI 跟进建议，以及主管查看下发任务执行反馈的更完整列表；真实飞书深度接入暂时后置。开发后请更新 dev-logs，并同步更新相关 context-pack 或 docs。
```

## 13. 当前项目进度总览

已完成：

- FastAPI 后端骨架。
- 本地 SQLite 演示数据库。
- 登录和四类演示账号。
- 咨询师工作台 `/demo`。
- 客户创建、客户池、客户详情页。
- 跟进记录、独立跟进工作台、跟进日历。
- 邀约到访、试听、爽约、取消、改期结果闭环。
- 客户成交、流失、暂缓结果登记。
- AI 攻单建议规则引擎 v1。
- 产品内知识库 v1：模型、接口、后台、编辑、停用、筛选。
- 知识库批量导入、预览和去重提示。
- 38 条知识库数据，包括话术、学科/心理、班型策略和 8 所成都锦江区学校公开资料。
- 跟进页按客户画像推荐知识和话术。
- 经营复盘 v1：近 7 天/近 30 天跟进质量、抗拒点、流失结果、知识缺口和建议动作。
- 任务中心 `/task-center`：超期、今日、邀约挽回、待方案、待成交等任务。
- 手动杂项任务 `manual_tasks`。
- 主管/校长/管理员下发任务。
- 今日任务和跟进记录联动，保存跟进后可自动完成任务。
- 主管看板 `/manager-dashboard`：团队数据、任务压力、任务处理记录、下发任务。
- 首页已收敛成四个主入口：今日任务、新增客户、全部客户、经营复盘。

最近 2026-07-12 的已知验证：

- `/health`、`/demo`、`/customer-pool`、`/task-center`、`/knowledge-admin`、`/manager-dashboard` 均可返回 200。
- 演示账号登录正常。
- 客户列表接口可返回 14 个客户。
- 知识库接口可返回 38 条知识。
- 任务中心接口返回完整结构。
- 客户池悬停简介卡片已修复。
- 知识库筛选区样式异常已修复。

## 14. 下一步开发建议

优先级最高：

1. 继续梳理“全部客户”的宏观 AI 跟进建议。
2. 让咨询师在客户池里能看到更高层的行动建议，例如同学校、同年级、同水平、同抗拒点客户的策略提示。
3. 完善主管查看下发任务执行反馈的列表，让主管能更清楚地知道任务是否被处理、何时处理、处理备注是什么。

后续再做：

- 飞书通知场景清单和消息模板：逾期跟进、邀约前提醒、爽约挽回、主管日报。
- 真实飞书开放平台接入：授权码换身份、回调地址、应用配置。
- 知识条目推荐、复制和采纳效果统计。
- 更细的流失复盘和建议完成情况追踪。

暂不优先：

- 真实大模型深接入。
- 复杂 CRM 权限后台。
- 复杂飞书深集成。
- 把本地数据库或真实客户数据提交到远程仓库。

## 15. 2026-07-13 产品 UX Skill 增量交接

- 已接收 `design-k12-consultant-ux.zip` 和 `2026-07-13_UX-Skill_增量交接说明.md`。
- 压缩包 SHA256 已核对为 `D076D5EB7A65A0C04A2EDC6E3D77D03AFAD051A67E770ACB6B6AF32B1563898F`，与交接说明一致。
- 已安装到 `C:\Users\HP\.codex\skills\design-k12-consultant-ux`，安装前本机不存在同名目录，无版本冲突。
- 本次只做 Skill 增量安装，没有覆盖或回退新电脑上的代码、数据库、文档和未提交改动。
- 后续页面职责、工作流、按钮层级、提醒优先级、表单和跨页面联动优化，优先使用 `$design-k12-consultant-ux` 审查。
- Hallmark、UI UX Pro Max 等视觉 Skill 只能在业务流程确定后使用。
- 已完成“客户池到跟进工作台”只读审查试运行；需彻底重启 Codex 后确认 Skill 在新会话中被自动识别。

## 16. 当前 Git 状态提醒

生成本手册时，当前工作区存在大量未提交改动和新增文件，包括但不限于：

- 新增或修改了任务中心、知识库、主管看板、客户详情、邀约、成交/流失等后端模块。
- 新增或修改了多个前端页面和静态 JS/CSS。
- 更新了 `context-pack`、`docs` 和 `dev-logs`。
- 存在 `task_plan.md`、`progress.md`、`findings.md` 等本地规划文件。

新 Codex 接手后第一件事必须执行：

```powershell
git status --short
```

不要直接执行：

```powershell
git reset --hard
git checkout -- .
```

除非用户明确要求，否则不要丢弃这些未提交改动。

## 17. 后续多设备同步建议

本次迁移建议用“整包复制”保证无损。

迁移稳定后，建议创建私有 GitHub 或 Gitee 仓库。同步原则：

- 代码、文档、context-pack、dev-logs、standards 用 Git 同步。
- `.env`、`local.db`、真实客户数据、API Key 不上传远程仓库。
- 每次开工先 `git pull`。
- 每次收工先 `git status`、`git add`、`git commit`、`git push`。

如果只是你自己两台电脑开发，也可以定期手动备份 `local.db`，避免演示数据丢失。
