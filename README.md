# 教培咨询师 AI 转化助手

## 2026-07-10 补充进度

- 跟进工作台保存到访/试听计划时，会同步生成正式邀约记录。
- 跟进日历支持登记邀约结果：已到访、试听完成、爽约、取消和改期。
- 登记到访/试听完成后会自动推进客户阶段。
- 新增客户详情页 `/customer-detail?customerId=...`，集中展示客户档案、跟进历史、邀约历史和成交/流失结果。
- 新增任务处理中心 `/task-center`，集中展示超期跟进、今日跟进、邀约挽回、待方案和待成交任务。
- 任务中心支持“已处理”和“稍后处理”，处理记录会写入 `customer_task_resolutions`。
- 新增主管看板 `/manager-dashboard`，按咨询师查看客户、任务压力、超期、邀约结果和成交/流失结果。
- 主管看板可查看最近任务处理记录，包含处理人、客户、状态、备注和稍后恢复时间。

面向 K12 教培机构咨询转化场景的 FastAPI 后端项目。

## 当前范围
- 咨询师用户与权限
- 客户档案管理
- 跟进记录管理
- AI 建议接口骨架
- 产品内知识库维护与推荐

## 本地开发
1. 如需覆盖默认配置，复制 `.env.example` 为 `.env`；仅做本地 SQLite 演示时可以不创建 `.env`
2. 创建虚拟环境：Windows 执行 `python -m venv .venv`；macOS/Linux 执行 `python3 -m venv .venv`
3. 安装依赖：Windows 执行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`；macOS/Linux 执行 `.venv/bin/python -m pip install -r requirements.txt`
4. 本地演示可先使用默认 SQLite：Windows 执行 `.\.venv\Scripts\python.exe -m app.scripts.create_tables`；macOS/Linux 执行 `.venv/bin/python -m app.scripts.create_tables`
5. 创建演示用户：Windows 执行 `.\.venv\Scripts\python.exe -m app.scripts.seed_demo_data`；macOS/Linux 执行 `.venv/bin/python -m app.scripts.seed_demo_data`
6. 启动服务：Windows 执行 `.\start_dev.ps1`；macOS/Linux 执行 `./start_dev.sh`
7. 打开展示页：`http://127.0.0.1:8000/demo`
8. 打开客户池：`http://127.0.0.1:8000/customer-pool`
9. 打开跟进日历：`http://127.0.0.1:8000/followup-calendar`
10. 从客户池或今日回访提示板进入独立跟进页，也可以直接访问：`http://127.0.0.1:8000/followup-workbench`
11. 打开知识库维护页：`http://127.0.0.1:8000/knowledge-admin`
12. 打开员工账号管理页：`http://127.0.0.1:8000/user-admin`
13. 从结构化 Markdown 导入知识库种子数据：Windows 执行 `.\.venv\Scripts\python.exe -m app.scripts.seed_knowledge_data`；macOS/Linux 执行 `.venv/bin/python -m app.scripts.seed_knowledge_data`

## 演示账号
- 手机号：`13800000000`
- 密码：`demo123456`

## 当前演示能力
- 咨询师工作台
- 今日重点回访提示板
- 客户建档
- 客户池概览与独立客户池页面
- 客户阶段占比图表
- 跟进日历周视图
- 邀约上门/试听时间冲突提醒
- 独立跟进工作台
- 跟进记录保存
- AI 攻单建议生成
- 知识库条目新增、编辑、筛选和停用
- AI 攻单建议调用知识库匹配的话术、学科知识和心理提示
- 从 `context-pack\knowledge-base\seed-data` 批量导入结构化知识种子
- 知识库后台支持种子导入预览，导入前可查看新增和重复条目
- 知识库后台可下载 Markdown、CSV、Excel 导入模板，并在预览时提示疑似相似内容和合规风险
- 知识库已包含班型策略种子，覆盖标准小班、插班、短期补差、定制组班和一对一个性化
- 知识库已包含 8 所成都锦江区代表性中小学公开资料，保留来源网址与采集日期
- 知识库后台支持知识缺口看板，可发现缺少学校资料和抗拒点话术的场景
- 咨询师工作台支持经营复盘，可切换近 7 天/近 30 天查看有效沟通、到访试听意向、抗拒点、流失结果和建议动作
- 周/月复盘可识别客户最新跟进计划是否超期，并给出处理建议
- 客户池支持登记成交、流失和暂缓结果；成交可记录课程、金额、课时，流失可记录原因和重新激活可能
- 客户池支持 Excel/CSV 智能导入：自动识别常见中文列名、人工修正字段、逐行预览、负责人控制、批次追踪和安全撤回

## 自动化回归测试

运行：

Windows：

```powershell
.\run_tests.cmd
```

macOS/Linux：

```bash
./run_tests.sh
```

测试使用独立内存数据库，不会修改 `local.db`。当前 124 项测试覆盖 8 位代表性客户的跨模块业务闭环、完整转化旅程、个人首次登录与工作空间保护、生产健康检查与容器契约、上线数据清洁检查、PostgreSQL 空库安全初始化、正式环境清洁初始化、PostgreSQL 与 SQLite 备份恢复、客户导入与安全撤回、AI 模型回退、知识业务闭环、系统状态与关键操作审计，以及管理权限、客户资料、主管任务、飞书通知卡片、飞书 OAuth、正式邀约日历同步、多维表格脱敏投影、知识效果和页面资源契约。

管理员系统检查接口：`GET /api/v1/system/status`。关键操作和未处理错误可分别通过 `/api/v1/system/audit-logs`、`/api/v1/system/errors` 查询。

飞书正式邀约日历同步默认关闭。`.\run_calendar_sync.cmd` 只预览待同步记录；开通并发布飞书日历权限后，才可将 `FEISHU_CALENDAR_MODE` 改为 `live` 并执行真实同步。2026-07-29 已用无敏感信息的单条邀约完成共享日历、日程创建和参与人添加联调，并校验飞书返回的目标 `user_id`；其余开发数据未发送。完整规则见 `docs/飞书日历同步_v1.md`。

## 正式环境初始化

正式上线不迁移当前 `local.db` 或任何演示数据，必须使用全新空的 PostgreSQL 数据库。使用 `app.scripts.initialize_production_database` 校验安全配置、PostgreSQL 方言和零现有表后创建表结构，再通过 `app.scripts.bootstrap_admin` 创建首个正式管理员。生产环境会阻止演示账号和内置示例知识写入。完整步骤见 `docs/正式上线清洁初始化_v1.md`。

创建首管理员后运行 `app.scripts.check_production_launch_readiness`，确认生产配置、账号和全部业务表均符合清洁上线要求。首发数据权限和隐私边界见 `docs/数据权限与隐私基线_v1.md`。

平台无关的 Docker 运行包和 `/health/live`、`/health/ready` 健康检查已经具备，部署顺序见 `docs/容器部署准备_v1.md`。当前开发电脑未安装 Docker，真实镜像构建需在部署电脑或服务器执行。

## 数据库备份

```powershell
.\backup_database.cmd
```

备份会保存到本地 `backups` 目录并自动校验，不会上传 GitHub。恢复前请阅读 `docs/数据库备份与恢复_v1.md`。

PostgreSQL 正式环境使用独立的 `pg_dump`、离线校验和空库恢复命令，说明见 `docs/PostgreSQL备份与恢复_v1.md`。当前开发电脑未安装 PostgreSQL 客户端工具，真实备份与恢复演练需在部署服务器确定后进行。

## 多设备同步
项目已初始化 Git，建议创建 GitHub 或 Gitee 私有仓库作为远程仓库。

常用流程：
```powershell
git pull
git add .
git commit -m "更新说明"
git push
```

## 文档入口
- [AGENTS.md](D:/教培ai项目/AGENTS.md)
- [PRD](D:/教培ai项目/docs/PRD_v1_教培咨询师AI转化助手.md)
- [SOP](D:/教培ai项目/docs/SOP_v1_咨询师转化流程与跟进表单.md)
- [数据库设计](D:/教培ai项目/docs/数据库表设计_v1_教培咨询师AI转化助手.md)
- [API 设计](D:/教培ai项目/docs/API接口清单_v1_教培咨询师AI转化助手.md)
- [网站与飞书产品边界](D:/教培ai项目/docs/网站与飞书产品边界_v2.md)
- [飞书原生产品架构（历史探索方案）](D:/教培ai项目/docs/飞书原生产品架构_v1.md)
- [FDE 岗位对齐与作品集路线](D:/教培ai项目/docs/FDE岗位对齐与作品集路线_v1.md)

## 2026-07-10 角色演示账号

| 角色 | 手机号 | 密码 | 说明 |
|---|---|---|---|
| 咨询师 | `13800000000` | `demo123456` | 普通咨询师工作台、客户池、跟进、任务中心 |
| 主管 | `13800000001` | `manager123456` | 可查看主管看板、用户列表和团队任务处理记录 |
| 校长 | `13800000002` | `principal123456` | 可查看团队级数据，为后续校区经营视角预留 |
| 管理员 | `13800000003` | `admin123456` | 可查看管理级数据，为后续系统维护预留 |

飞书本地联调已预留账号映射：

| 角色 | `feishu_open_id` | `feishu_union_id` |
|---|---|---|
| 咨询师 | `ou_demo_consultant` | `on_demo_consultant` |
| 主管 | `ou_demo_manager` | `on_demo_manager` |
| 校长 | `ou_demo_principal` | `on_demo_principal` |
| 管理员 | `ou_demo_admin` | `on_demo_admin` |

飞书 OAuth 授权码登录已经通过真实主管账号验收：`GET /api/v1/auth/feishu/config` 返回免登配置状态，`POST /api/v1/auth/feishu/login` 使用一次性 `code` 换取系统 token。默认禁止只凭 `open_id` 或 `union_id` 登录。四类通知现优先发送带业务按钮的飞书卡片，没有有效业务网址时自动降级为文本。
