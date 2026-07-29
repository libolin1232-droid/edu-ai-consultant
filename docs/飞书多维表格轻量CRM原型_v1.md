# 飞书多维表格轻量 CRM 原型 v1

## 1. 目标

当主管需要在飞书内快速筛选团队客户阶段、正式邀约和待办风险时，系统提供一份脱敏、只读、可刷新投影，帮助主管发现异常并返回转化助手处理，不再手工整理重复 Excel。

多维表格不是正式业务数据源：

- 客户、跟进、任务、邀约、结果和审计仍以系统数据库为准。
- 多维表格 v1 不允许回写客户阶段、任务完成、邀约结果或成交/流失。
- 所有正式操作必须返回转化助手，继续执行角色权限、状态机和业务证据校验。

## 2. 三个协作视图

### 客户推进

用于按阶段、年级、科目、负责人和下一承诺筛选客户。

包含：

- 客户代号；
- 当前阶段；
- 年级、意向科目；
- 负责人；
- 按当前阶段生成的标准下一步动作；
- 最近跟进、下次跟进和下一正式邀约时间；
- 系统客户编号。

### 正式邀约

用于查看到访和试听/测评安排及执行结果。

包含：

- 邀约代号、客户代号；
- 邀约类型、状态和开始时间；
- 负责人、意向科目、校区；
- 系统邀约编号。

### 待办风险

用于按优先级、超期状态和负责人发现任务压力。

包含：

- 任务代号、客户代号；
- 任务类型、优先级和截止时间；
- 是否超期、当前阶段和负责人；
- 返回系统的处理入口；
- 系统任务编号。

## 3. 隐私边界

v1 不向多维表格投影：

- 家长姓名、学生姓名；
- 手机号、微信号；
- 当前学校、成绩和学习情况原文；
- 抗拒点、沟通记录；
- AI 建议原文；
- 邀约结果备注或手工任务描述。

三个视图只通过稳定的客户代号关联。当前原型限定主管、校长、管理员和工作空间所有者预览；咨询师不能读取团队投影，避免同事客户资料横向共享。

## 4. 当前接口

```text
GET /api/v1/bitable-sync/preview
GET /api/v1/bitable-sync/config
POST /api/v1/bitable-sync/setup
POST /api/v1/bitable-sync/refresh
```

预览接口返回：

- `source_of_truth=system_database`；
- `writeback_enabled=false`；
- `visibility_scope=manager_only_masked`；
- 排除字段清单；
- 三张表的字段定义和脱敏记录。

`setup` 使用应用身份为当前工作空间绑定一个独立 Base，并初始化三张表。`refresh` 支持：

- `data_mode=synthetic`：只写入固定合成验收记录；
- `data_mode=workspace_projection`：写入当前工作空间脱敏投影，必须额外确认 `confirm_masked_projection=true`。

所有真实飞书写操作都要求 `confirm_live=true`，且仅主管、校长、管理员或工作空间所有者可以执行。

## 5. 当前进度

- 使用应用身份创建或复用机构独立多维表格；
- 使用工作空间级绑定保存三张表编号，避免不同机构串表；
- 使用稳定业务代号批量新增、更新和删除，重复刷新不制造重复记录；
- 首次刷新会删除飞书新表自动生成的空白记录；
- 飞书失败只记录绑定错误，不回滚系统客户、任务或邀约；
- 操作写入系统审计，但不记录 App Secret 或真实业务内容。

下一步在人工确认合成表字段后，才执行 `workspace_projection` 脱敏数据验收；当前没有把开发库客户投影发送到飞书。

### 2026-07-29 应用身份与三表验收

- 已使用 `tenant_access_token` 创建应用自有测试多维表格。
- 已将原测试表整理为“客户推进”，并新增“正式邀约”和“待办风险”。
- 已删除 10 条飞书默认空白记录，每张表写入一条固定合成记录。
- 第二次刷新结果为新增 0、删除 0、更新 3，没有生成重复记录。
- 已将真实主管飞书账号添加为只读协作者。
- 当前只读投影不需要多维表格的用户身份权限。
- 只有未来需要操作用户本人创建的多维表格、写入用户个人云空间或代表用户执行操作时，才评估增加用户身份权限。
- 本次未写入开发库客户投影或任何真实客户资料。

## 6. 验收标准

- 主管可预览当前工作空间三个视图。
- 咨询师访问返回 403。
- 第二机构数据不会进入当前机构投影。
- 返回内容不包含隐私排除字段的原始值。
- 日期使用毫秒时间戳，字段定义可直接映射到多维表格字段类型。
- 多维表格故障不能影响系统客户、任务或邀约保存。
- 任何飞书端编辑都不会在 v1 回写正式业务状态。

## 7. 官方依据

- 多维表格概述：`https://open.feishu.cn/document/server-docs/docs/bitable-v1/bitable-overview`
- 创建多维表格：`https://open.feishu.cn/document/server-docs/docs/bitable-v1/app/create`
- 新增字段：`https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-field/create`
- 批量新增记录：`https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/batch_create`
- 批量更新记录：`https://open.feishu.cn/document/server-docs/docs/bitable-v1/app-table-record/batch_update`
- 批量删除记录：`https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/bitable-v1/app-table-record/batch_delete`
