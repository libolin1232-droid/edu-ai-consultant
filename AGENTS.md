# AGENTS.md

## 项目说明

本项目是 `教培咨询师 AI 转化助手`，面向 K12 教育培训机构的咨询师转化业务。

核心目标：帮助咨询师更规范地管理客户、记录跟进、安排邀约、获得 AI 攻单建议，并逐步沉淀学科知识语料库和流失复盘能力。

用户不是程序员，协作时请优先使用通俗中文解释，少用术语；能直接推进开发时不要只停留在建议。

## 新对话优先阅读顺序

如果上下文不足、新开对话、或需要快速恢复项目现场，请先阅读：

1. `context-pack/07_remote_handoff_2026-07-23.md`（从 GitHub 换设备接管时优先）
2. `context-pack/README.md`
3. `context-pack/01_project_snapshot.md`
4. `context-pack/02_current_progress.md`
5. `context-pack/03_next_plan.md`
6. `context-pack/04_new_chat_prompt.md`
7. `context-pack/05_knowledge_base_plan.md`

然后再根据具体任务阅读 `docs`、`standards` 和代码文件。

## 主要目录

```text
D:\教培ai项目\app              后端与演示页面代码
D:\教培ai项目\docs             产品、商业、SOP、数据库、API 文档
D:\教培ai项目\standards        开发、技术、设计、文档维护规范
D:\教培ai项目\dev-logs         每日开发日志
D:\教培ai项目\context-pack     新对话续接资料包
```

## 重要文档

```text
D:\教培ai项目\docs\PRD_v1_教培咨询师AI转化助手.md
D:\教培ai项目\docs\商业分析_v1_教培咨询师AI转化助手.md
D:\教培ai项目\docs\SOP_v1_咨询师转化流程与跟进表单.md
D:\教培ai项目\docs\数据库表设计_v1_教培咨询师AI转化助手.md
D:\教培ai项目\docs\API接口清单_v1_教培咨询师AI转化助手.md
```

## 工作原则

- 优先保证 MVP 可演示、可理解、可持续迭代。
- 优先围绕咨询师转化业务闭环，而不是做大而全 CRM。
- AI 能力遵循：规则优先、模型兜底、结构化输出。
- 开发前先确认当前 Git 状态，避免覆盖用户已有改动。
- 开发后更新当日开发日志。
- 影响业务流程、数据结构、接口时，同步更新相关文档或 context-pack。

## 本地启动

```powershell
cd D:\教培ai项目
.\start_dev.ps1
```

演示入口：

```text
http://127.0.0.1:8000/demo
```

演示账号：

```text
手机号：13800000000
密码：demo123456
```

## 当前关键页面

```text
http://127.0.0.1:8000/demo
http://127.0.0.1:8000/customer-pool
http://127.0.0.1:8000/followup-workbench
http://127.0.0.1:8000/followup-calendar
```

## 辅助 Skill 说明

旧电脑曾安装：

```text
C:\Users\DELL\.codex\skills\book-to-skill
```

当前新电脑 `C:\Users\HP` 下未安装该 Skill。它只用于把 PDF、DOCX、网页等资料整理成结构化知识，不负责开发上下文记录；项目上下文仍通过 `context-pack` 和 `dev-logs` 维护。

用途：

- 适合把 PDF、DOCX、网页、Markdown、TXT 等资料整理成结构化知识。
- 可用于前期处理学科资料、SOP、话术、学校信息。
- 不建议直接作为产品线上知识库；产品内知识库仍需在本项目中建表、建接口、建后台维护页面。

注意：如后续需要继续批量加工资料，可在新电脑重新安装；新安装的 Codex skill 通常需要重启 Codex 后才能在技能列表中自动出现。

## 项目专属产品 UX Skill

已安装：

```text
项目专属产品 UX Skill：design-k12-consultant-ux
个人安装路径：C:\Users\HP\.codex\skills\design-k12-consultant-ux
```

用途：

- 审查和设计页面职责、工作流、按钮层级、提醒优先级、表单与跨页面联动。
- 页面或工作流调整前，优先调用 `$design-k12-consultant-ux` 确认业务闭环和验收标准。
- Hallmark、UI UX Pro Max 等视觉工具只能在业务流程确定后使用，视觉调整不得破坏已确认的业务逻辑。

## 下一阶段建议

优先开发 `知识库 v1`：

- 建立知识条目模型。
- 增加知识库接口。
- 增加后台录入和编辑页面。
- 让 AI 攻单建议调用知识库，而不是只依赖写死规则。
- 后续支持周/月流失复盘。
