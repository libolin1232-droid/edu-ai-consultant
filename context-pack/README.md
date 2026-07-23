# 项目续接资料包

这个文件夹用于解决“上下文不够、新开对话、换设备继续开发”时的信息断层问题。

新对话开始时，可以先让 AI 阅读本文件夹，通常按下面顺序：

1. `07_remote_handoff_2026-07-23.md`（跨设备接管时优先）
2. `01_project_snapshot.md`
3. `02_current_progress.md`
4. `03_next_plan.md`
5. `04_new_chat_prompt.md`
6. `05_knowledge_base_plan.md`
7. `06_new_computer_handoff_manual.md`（较早的整包迁移历史说明）
8. `knowledge-base/README.md`

持续功能盘点与最终交付清单：

- `..\docs\功能清单_v1_教培咨询师AI转化助手.md`

## 使用方式

如果你以后重新开一个 Codex 对话，可以直接说：

```text
请先阅读 D:\教培ai项目\context-pack 里的文件，理解当前项目目标、进度、下一步计划，再继续开发。
```

如果你已经整理了新的学科资料、SOP、话术、学校信息，也可以先放到：

```text
D:\教培ai项目\context-pack\source-materials
```

后续可以使用已安装的 `book-to-skill` 把资料先整理成结构化知识，再由项目内的知识库功能吸收。

飞书通知正式联调所需资料和配置步骤见 `docs/飞书通知配置_v1.md`。

## 知识库整理入口

第一批原始资料放入后，知识库整理工作台位于：

```text
D:\教培ai项目\context-pack\knowledge-base
```

这里记录了资料清单、销售转化知识体系、创意营销案例库、去重导入规则、资料缺口和首批可导入场景。
