# 当前进度

## 已完成能力

- FastAPI 项目骨架。
- 本地 SQLite 数据库。
- 演示账号登录。
- 咨询师工作台 `/demo`。
- 客户创建表单，包含家长电话、孩子学校、年级、科目、成绩层级、学习状态等字段。
- 今日重点回访提示板，突出回访人数、重点收单、重点邀约试听等信息。
- 客户池概览，使用图表展示不同客户等级、阶段和总人数。
- 独立客户池页面 `/customer-pool`。
- 独立跟进工作台 `/followup-workbench`。
- 跟进日历 `/followup-calendar`。
- 邀约上门/试听时间可同步到日历。
- 邀约时间冲突时给出提醒。
- AI 攻单建议接口。
- AI 规则引擎 v1：按抗拒点输出不同策略、话术、信心反馈和知识提示。

## 最近一次 Git 提交

```text
12000f0 Add objection-based suggestion rule engine
```

## 当前核心页面

```text
http://127.0.0.1:8000/demo
http://127.0.0.1:8000/customer-pool
http://127.0.0.1:8000/followup-workbench
http://127.0.0.1:8000/followup-calendar
```

## 当前 AI 规则引擎覆盖场景

- 价格太高。
- 已在别家补习。
- 距离太远。
- 家长要再考虑。
- 咨询师专业信任不足。
- 学习进度不匹配，需要定制班型。
- 时间不合适。
- 孩子不愿意。

## 已安装工具

已安装 Codex skill：

```text
C:\Users\DELL\.codex\skills\book-to-skill
```

用途：

- 把 PDF、DOCX、Markdown、网页、TXT 等资料整理成结构化 agent skill。
- 适合作为“资料加工器”，用于前期整理学科资料、SOP、话术、学校信息。
- 不建议直接当产品线上知识库，产品知识库仍应做进本项目数据库和后台页面。

注意：

```text
安装新 skill 后通常需要重启 Codex 才能在技能列表中自动出现。
```
