# 教培咨询师 AI 转化助手 API 接口清单 v1

## 2026-08-01 当前已实现补充：个人首次登录

- `POST /api/v1/auth/login`：账号从未加入任何工作空间且未指定 `workspace_id` 时，自动创建唯一的个人工作空间并返回可用令牌。
- `POST /api/v1/auth/feishu/login`：已绑定且启用的飞书账号满足相同条件时，也会自动创建个人工作空间。
- 重复登录复用原个人空间，不重复创建；自动创建记录 `workspace.personal_create` 操作审计。
- 明确传入无权限 `workspace_id`、已有停用成员关系或只有不可用空间时仍返回 `403`，不会借自动开通绕过权限。

## 2026-07-26 当前已实现补充：组织成员生命周期

- `POST /api/v1/workspaces/personal`：当前账号自助创建唯一个人工作空间。
- `GET /api/v1/workspaces/invitations`：查看当前团队邀请；普通主管只看自己创建的邀请。
- `POST /api/v1/workspaces/invitations`：创建团队邀请，返回只展示一次的 `invite_token`。
- `POST /api/v1/workspaces/invitations/{invitation_id}/revoke`：撤销尚未接受的邀请。
- `POST /api/v1/auth/invitation-preview`：使用邀请码查看机构名称、脱敏手机号、角色、有效期和是否已有账号。
- `POST /api/v1/auth/accept-invitation`：新账号创建后加入，已有账号验证原密码后加入，并返回绑定目标团队的令牌。
- `PATCH /api/v1/users/{user_id}/supervisor`：调整咨询师直属主管。
- `POST /api/v1/workspaces/owner-transfer`：当前机构所有者确认完整机构名称后，把所有权交给当前团队启用成员。

安全与权限：
- 数据库只保存邀请码哈希，接口日志和操作审计不记录邀请码原文。
- 主管只能邀请、管理和停用自己的直属咨询师；校长、管理员和机构所有者可以调整跨主管归属。
- 创建咨询师必须指定有效直属主管；主管仍有在职咨询师时不能停用。
- 机构所有者不能直接停用或修改角色，需要先完成所有者交接。
- 所有者交接成功后权限立即生效；旧所有者保留原成员角色和历史，新所有者成为当前团队唯一所有者。

## 2026-07-24 当前已实现补充：工作空间与客户归属

- `POST /api/v1/auth/login` 可选传入 `workspace_id`，返回绑定该空间的令牌。
- `GET /api/v1/auth/workspaces` 返回当前账号可用空间、空间类型、当前角色和是否所有者。
- `POST /api/v1/auth/switch-workspace` 传入 `workspace_id`，验证成员状态后返回新令牌。
- 客户响应增加 `pool_manager_id`、`can_edit` 和 `can_assign`。
- 主管资源池客户可通过原客户负责人转交接口一次性分配给当前机构的在职咨询师。
- 停用咨询师会自动把其客户、未完成任务和未来有效邀约交给直属主管；历史记录不改署名。
- 管理角色可查看已分配客户，但客户资料、跟进、邀约、结果、AI 建议生成和客户流程任务保持只读。

## 2026-07-15 当前已实现补充：知识采纳率与清理机制

### 咨询师知识采纳表现
- `GET /api/v1/knowledge/consultant-performance`

查询参数：
- `period`：`7d`、`30d`、`all`、`custom`。
- `start_date`、`end_date`：自定义周期使用。
- `consultant_id`：管理角色可指定咨询师；咨询师只能查看本人。
- `min_sample_size`：最低知识使用动作样本量。

统计口径：
- 采纳率 = 采纳动作数 / 全部知识使用动作数，结果始终为 0% 至 100%。
- 咨询师查看本人；主管、校长和管理员默认查看团队成员列表。
- 成交率仅使用已采纳知识且已经登记最终结果的客户。
- 返回 `no_activity`、`observe_more`、`low_adoption`、`active` 状态提示，不作为员工自动评分。

### 知识价值与低效候选
- `GET /api/v1/knowledge/effectiveness` 返回条目 `is_active` 状态。
- `high_value`：达到最低结果样本量且成交率不低于 60%。
- `high_adoption_low_conversion`：采纳客户达到最低样本量且成交率低于 30%。
- 低效候选只能由管理角色人工确认后通过 `PATCH /api/v1/knowledge/{knowledge_id}` 停用。
- 停用后 AI 不再推荐该条目，但历史使用和客户结果继续保留用于复盘。

## 2026-07-15 当前已实现补充：主管任务反馈与能力问题追踪

### 主管任务执行台账
- `GET /api/v1/tasks/manual`

查询参数：
- `assigned_to`：按执行咨询师筛选。
- `status`：按 `pending`、`deferred`、`resolved`、`cancelled` 筛选。
- `limit`：返回数量，默认 100，最大 300。

权限与返回：
- 仅主管、校长和管理员可访问。
- 返回待执行、逾期、延期、完成、取消数量及任务明细。
- 明细包含执行人、下发人、关联客户、截止时间、完成时间和执行反馈。

### 咨询师能力问题信号
- `GET /api/v1/dashboard/capability-issues`

权限与口径：
- 仅主管、校长和管理员可访问。
- 基于现有业务数据归纳跟进记录、客户结果、阶段推进、主管任务、邀约挽回和知识应用问题。
- 返回规则信号和示例客户，不自动形成员工评分或业务定性。
- 每项信号返回建议辅导任务标题与说明，由主管确认后通过现有手动任务接口下发。

### 主管任务完成规则
- `POST /api/v1/tasks/{task_id}/resolve`
- 当任务类型为 `manual_task` 且状态为 `resolved` 时，`notes` 必填；空结果返回 `422`。
- 关联已成交或已流失客户的主管任务仍保留在任务中心，支持结果补录和复盘类工作。

## 2026-07-10 当前已实现补充：邀约结果接口

### 邀约列表
- `GET /api/v1/appointments`

查询参数：
- `customer_id`
- `status`

用途：查询当前咨询师可见的到访、试听邀约记录。

### 创建邀约
- `POST /api/v1/appointments`

请求示例：
```json
{
  "customer_id": "uuid",
  "appointment_type": "visit",
  "scheduled_at": "2026-07-11T10:00:00+08:00",
  "source_followup_id": "uuid",
  "result_notes": "家长同意周六到校测评"
}
```

### 更新邀约结果
- `PATCH /api/v1/appointments/{appointment_id}`

支持状态：`scheduled`、`arrived`、`completed`、`no_show`、`cancelled`、`rescheduled`。

说明：
- `arrived` 会把客户推进到 `visited_wait_trial`。
- `completed` 且邀约类型为 `trial` 时，会把客户推进到 `trial_wait_plan`。
- `rescheduled` 需要提供 `rescheduled_to` 或新的 `scheduled_at`。
- 邀约结果只允许把客户推进到更后的正常业务阶段；补录或修改旧邀约不会让已进入方案、报价或结果阶段的客户倒退。

### 邀约变更历史
- `GET /api/v1/appointments/{appointment_id}/history`

用途：
- 按时间倒序返回该邀约的时间、状态和结果备注变更记录。
- 返回变更类型、变更前后状态、变更前后安排时间、变更前后备注、操作人和操作时间。
- 权限与邀约详情一致：咨询师只能查看本人负责客户且由本人承接的邀约，管理角色按现有范围查看。

历史规则：
- `PATCH /api/v1/appointments/{appointment_id}` 产生实际变化时追加历史，不修改旧历史。
- 仅重复提交完全相同的数据时不制造空历史。
- `appointment_recovery` 任务编号包含邀约编号、当前异常状态和本次安排时间；同一邀约再次异常会生成新任务，旧任务处理记录继续保留。

## 2026-07-10 当前已实现补充：任务中心接口

### 任务中心
- `GET /api/v1/tasks`

用途：
- 汇总当前咨询师需要处理的任务。
- 客户相关任务由客户阶段、最新跟进计划和邀约结果自动推导。
- 杂项任务/主管下发任务来自 `manual_tasks`，可不绑定客户。

返回字段摘要：
- `total`：全部待办数
- `high_count`：高优先级任务数
- `overdue_count`：超期任务数
- `appointment_recovery_count`：邀约挽回任务数
- `close_action_count`：待方案/待成交任务数
- `items`：任务列表

当前任务类型：
- `first_touch`：新客户待首次触达
- `today_followup`：今日应跟进
- `overdue_followup`：超期未跟进
- `appointment_recovery`：爽约/取消/改期后待挽回
- `schedule_trial`：客户已到访但尚未形成正式试听/测评邀约
- `plan_after_trial`：试听后待出方案
- `close_quote`：报价后待成交
- `pause_reactivation`：暂缓客户到达建议恢复日期后待重新联系
- `weekly_maintenance`：成交客户首次或本周维护；只认可有效的已成交阶段维护跟进
- `manual_task`：杂项任务或主管/校长下发任务

暂缓任务规则：
- 暂缓结果必须提供 `pause_until`，格式为 `YYYY-MM-DD`。
- 恢复日期前不生成旧跟进、阶段或邀约挽回任务。
- 到达恢复日期后只生成一条 `pause_reactivation`，并同步进入今日任务。
- 无效沟通不结束暂缓；保存有效沟通并选择正常业务阶段后，系统结束当前暂缓状态。
- 兼容历史缺少恢复日期的暂缓记录，这类记录会生成高优先级补救任务。

正式邀约去重规则：
- 已由跟进生成正式邀约时，不再按同一条跟进生成普通今日或逾期跟进任务，正式安排由邀约日历承载。
- 爽约、取消或改期时只生成 `appointment_recovery`；挽回任务未处理前不重复生成阶段任务。
- 挽回处理完成后，如客户仍处于到访待试听且没有新的正式试听邀约，生成 `schedule_trial`。
- `schedule_trial`、`plan_after_trial`、`close_quote` 等阶段任务优先于旧跟进时间，不重复生成普通逾期提醒。

### 手动/下发任务
- `POST /api/v1/tasks/manual`
- `PATCH /api/v1/tasks/manual/{manual_task_id}`

用途：
- 咨询师可给自己记录杂项任务。
- 主管、校长、管理员可给指定咨询师下发任务。
- 任务可选择绑定客户，也可以作为独立待办进入首页今日任务和任务中心；邀约日历只展示正式邀约。

创建请求示例：
```json
{
  "title": "整理明天到访接待材料",
  "description": "确认测评卷、接待话术和老师时间",
  "priority": "medium",
  "due_at": "2026-07-11T15:00:00+08:00",
  "assigned_to": null,
  "customer_id": null
}
```

更新请求示例：
```json
{
  "due_at": "2026-07-11T16:00:00+08:00",
  "notes": "已调整到下午处理"
}
```

### 任务处理回写
- `POST /api/v1/tasks/{task_id}/resolve`

用途：
- 将杂项任务、主管下发任务或已产生业务证据的自动任务登记为已处理，也可将当前任务安排为稍后处理。
- 首次触达、今日/逾期跟进、安排试听、试听后方案、成交推进、成交后维护、暂缓恢复和流失重新激活均为证据型流程任务；任务仍在实时待办中时直接提交 `resolved` 返回 `422`。
- 对应跟进、正式邀约、阶段推进或客户结果生效后，实时任务会自动退出；页面可按原任务编号补记处理记录。
- `close_quote` 必须先通过客户详情登记成交、流失或暂缓结果；`weekly_maintenance`、`pause_reactivation` 和 `lost_reactivation` 必须先保存符合条件的有效跟进。
- `manual_task` 完成时必须填写执行结果；`appointment_recovery` 完成时必须填写挽回结果。
- 稍后处理的任务会在 `resume_at` 到期前隐藏。

请求示例：
```json
{
  "status": "deferred",
  "notes": "家长说明明天上午方便沟通",
  "resume_at": "2026-07-11T09:00:00+08:00"
}
```

### 任务处理记录
- `GET /api/v1/tasks/resolutions`

用途：
- 查看最近任务处理记录。
- 咨询师账号仅返回本人处理记录。
- 主管、校长、管理员账号返回全体处理记录。

查询参数：
- `limit`：默认 20，最大 100。

## 2026-07-10 当前已实现补充：主管看板接口

### 主管看板
- `GET /api/v1/dashboard/manager`

用途：
- 按咨询师汇总客户、跟进、任务、邀约和成交/流失结果。
- 咨询师账号返回本人统计；主管、校长、管理员账号返回全体咨询师统计。

返回字段摘要：
- `total_consultants`
- `total_customers`
- `active_customers`
- `total_tasks`
- `high_tasks`
- `overdue_tasks`
- `appointment_recovery_count`
- `items`

单个咨询师字段摘要：
- 客户数：`total_customers`、`active_customers`
- 结果数：`won_customers`、`lost_customers`
- 跟进数：`total_followups`、`valid_followups`、`valid_contact_rate`
- 任务数：`total_tasks`、`high_tasks`、`overdue_tasks`
- 邀约数：`appointment_total`、`appointment_success_count`、`appointment_recovery_count`
- 风险：`risk_level`、`suggestion`

## 1. 文档目的
这份文档定义 MVP 第一版的核心接口，作为后端开发、飞书接入和后续前端展示的统一依据。

设计原则：
- API First
- REST 风格优先
- 先满足核心业务闭环
- 尽量保持接口语义清晰

## 2. 接口范围
第一版建议分为 7 组接口：

1. 认证与用户接口
2. 客户管理接口
3. 跟进记录接口
4. AI 建议接口
5. 学科语料接口
6. 管理看板接口
7. 周报/月报复盘接口

## 3. 认证与用户接口

### 3.1 登录
- `POST /api/v1/auth/login`

用途：
- 账号密码登录

请求体：
```json
{
  "mobile": "13800000000",
  "password": "******"
}
```

返回：
```json
{
  "access_token": "jwt-token",
  "token_type": "bearer",
  "user": {
    "user_id": "uuid",
    "name": "张老师",
    "role": "consultant"
  }
}
```

### 3.2 飞书登录预留
- `POST /api/v1/auth/feishu/login`

用途：
- 后续用于飞书身份换取系统用户身份

### 3.3 当前用户信息
- `GET /api/v1/users/me`

用途：
- 获取当前登录用户资料和角色

## 4. 客户管理接口

### 4.1 创建客户
- `POST /api/v1/customers`

用途：
- 新建客户档案

请求体示例：
```json
{
  "parent_name": "王女士",
  "student_grade": "初二",
  "intent_subject": "数学",
  "lead_source": "walk_in",
  "phone": "13800000000",
  "owner_id": "uuid"
}
```

### 4.2 客户列表
- `GET /api/v1/customers`

常用查询参数：
- `stage`
- `owner_id`
- `lead_source`
- `keyword`
- `page`
- `page_size`

用途：
- 按角色权限查看客户池

### 4.3 客户详情
- `GET /api/v1/customers/{customer_id}`

用途：
- 查看客户主档案、最近跟进、当前阶段

### 4.4 更新客户
- `PATCH /api/v1/customers/{customer_id}`

用途：
- 更新客户基础信息、阶段、绑定人

### 4.5 客户阶段流转
- `POST /api/v1/customers/{customer_id}/stage-transition`

用途：
- 单独做阶段变更并写入日志

请求体示例：
```json
{
  "to_stage": "invited_wait_visit",
  "reason": "家长同意周末到店测评"
}
```

### 4.6 查询客户转化结果
- `GET /api/v1/customers/{customer_id}/outcome`

用途：
- 查询客户是否已登记成交、流失或暂缓结果

### 4.7 保存客户转化结果
- `PUT /api/v1/customers/{customer_id}/outcome`

用途：
- 成交时记录课程、成交金额和课时
- 流失时记录流失原因及是否可重新激活
- 暂缓时记录建议恢复日期
- 保存后自动同步客户当前阶段并写入阶段日志
- 暂缓时 `pause_until` 必填且必须为 `YYYY-MM-DD`；恢复日前自动任务暂停，到期后生成恢复跟进任务
- 暂缓客户重新完成有效沟通后，客户恢复到本次确认阶段，当前暂缓结果结束并写入审计记录

请求体示例：
```json
{
  "status": "won",
  "course_name": "初二数学暑期班",
  "deal_amount": 9800,
  "lesson_hours": 60,
  "notes": "家长已确认合同和开课时间"
}
```

暂缓请求示例：

```json
{
  "status": "paused",
  "pause_until": "2026-08-01",
  "notes": "等待期末考试结束后重新联系"
}
```

## 5. 跟进记录接口

### 5.1 创建跟进记录
- `POST /api/v1/followups`

用途：
- 录入一次完整跟进

请求体示例：
```json
{
  "customer_id": "uuid",
  "followup_time": "2026-07-03T14:00:00+08:00",
  "channel": "phone",
  "is_valid_contact": true,
  "stage_at_followup": "contacted_wait_invite",
  "surface_feedback": "家长说先考虑一下",
  "primary_objection": "need_consideration",
  "guessed_real_reason": "对机构专业度仍不够信任",
  "willing_to_visit": true,
  "willing_to_trial": true,
  "communication_summary": "家长关注初二数学难度变化，愿意周末来测评",
  "next_action": "确认周末到店时间",
  "next_followup_at": "2026-07-04T10:00:00+08:00",
  "raw_input_text": "今天电话聊了十分钟..."
}
```

### 5.2 跟进列表
- `GET /api/v1/followups`

查询参数建议：
- `customer_id`
- `consultant_id`
- `date_from`
- `date_to`
- `is_valid_contact`
- `primary_objection`

### 5.3 跟进详情
- `GET /api/v1/followups/{followup_id}`

用途：
- 查看跟进详情、AI 建议、关联语料

### 5.4 更新跟进记录
- `PATCH /api/v1/followups/{followup_id}`

用途：
- 修改跟进信息，补充缺失字段

### 5.5 自然语言预解析
- `POST /api/v1/followups/parse`

用途：
- 咨询师先输入自然语言，系统先做结构化提取，不直接落库

请求体示例：
```json
{
  "raw_input_text": "今天和家长电话聊了十分钟，孩子初二，数学偏弱..."
}
```

返回示例：
```json
{
  "parsed_result": {
    "student_grade": "初二",
    "intent_subject": "数学",
    "primary_objection": "distance_far",
    "willing_to_visit": true
  },
  "missing_fields": [
    "next_followup_at"
  ]
}
```

## 6. AI 建议接口

### 6.1 生成 AI 跟进建议
- `POST /api/v1/ai/followups/{followup_id}/suggestions`

用途：
- 对某次有效跟进生成 AI 建议

返回示例：
```json
{
  "suggestion_id": "uuid",
  "conflict_warning": null,
  "strategy_direction": "先强化专业信任，再锁定周末到店",
  "recommended_script": "您现在最担心的其实是孩子进入初二后难度明显上升...",
  "confidence_feedback": "这次你已经抓到了家长对阶段难度的关注点，下一步重点是把专业感讲透。",
  "knowledge_tip": "可补充初二数学知识量和函数入门带来的变化。",
  "model_provider": null,
  "model_name": null,
  "prompt_version": null,
  "latency_ms": null,
  "token_input": null,
  "token_output": null,
  "feedback": null,
  "referenced_knowledge": [
    {
      "knowledge_id": "uuid",
      "item_type": "subject",
      "title": "初二数学阶段特点",
      "category": "学科知识",
      "is_active": true
    }
  ]
}
```

规则说明：
- 若 `is_valid_contact = false`，接口直接返回规则 SOP，不走大模型。
- `referenced_knowledge` 明确返回本次建议引用的启用知识条目，便于前端展示和后续追溯。
- 部署示例默认 `AI_MODEL_PROVIDER=disabled`；开发环境可显式配置为 `moonshot`。
- 模型启用后只增强策略、话术和信心反馈；超时、错误或结构无效时自动返回规则与知识库建议。
- 返回并保存供应商、模型、提示词版本、耗时和 Token；`status=fallback_rule` 表示已执行规则回退。
- 同一跟进短时间重复生成、工作空间每日次数或 Token 达到保护上限时，不再请求外部模型，继续返回规则与知识库建议。
- 保护原因保存在 `raw_json.model_fallback_reason`，可能为 `retry_cooldown`、`daily_request_limit` 或 `daily_token_limit`。

### 6.2 查看某次跟进的 AI 建议列表
- `GET /api/v1/ai/followups/{followup_id}/suggestions`

用途：
- 查看历史建议、重试结果和版本差异

### 6.3 记录 AI 建议反馈
- `PUT /api/v1/ai/suggestions/{suggestion_id}/feedback`

请求示例：
```json
{
  "decision": "adopted",
  "reason": null
}
```

规则说明：
- `decision` 只允许 `adopted` 或 `not_applicable`。
- 同一建议只保留一条当前反馈，重复提交会更新选择，不会制造重复统计。
- 只有拥有该客户编辑权限的人可以提交；主管查看他人客户时不能代替咨询师反馈。
- 原始 AI 建议、模型、Token 和耗时不会因反馈修改。

### 6.4 查看 AI 建议效果
- `GET /api/v1/ai/performance?days=30`

用途：
- 支持近 7 天、30 天和 90 天统计。
- 咨询师查看本人客户，管理角色查看当前工作空间。
- 返回建议数、覆盖客户数、模型增强数、规则回退数、用量保护触发数、反馈覆盖率、采纳率、平均耗时和 Token 用量。
- 当前只提供实际用量，不根据易变的服务商价格自动估算金额。

### 跟进与邀约联动规则

- 创建或更新跟进时，若 `stage_at_followup = invited_wait_visit`，系统自动创建或更新一条 `visit` 正式邀约。
- 若 `stage_at_followup = contacted_wait_trial`，表示沟通后直接预约试听/测评，系统自动创建或更新一条 `trial` 正式邀约。
- 若 `stage_at_followup = visited_wait_trial`，系统自动创建或更新一条 `trial` 正式邀约。
- 正式邀约通过 `source_followup_id` 与跟进记录关联，同一跟进不会重复创建邀约。
- 邀约时间使用跟进的 `next_followup_at`，接口返回时统一补充 UTC 时区标记。
- `primary_objection = other` 时，前端必须要求填写具体情况，并通过 `guessed_real_reason` 保留原文供历史查看。

## 7. 学科语料接口

当前 MVP 已先实现统一知识库接口 `/api/v1/knowledge`，用于维护销售话术、学科知识、学生心理和启发案例。原 `knowledge-assets` 可作为后续更细拆分时的接口方向。

权限规则：
- 咨询师可查询知识、获取推荐、查看单条知识并记录复制/采纳行为。
- 主管、校长和管理员可新增、编辑、停用、删除、批量导入知识，并查看缺口和使用汇总。
- 咨询师访问维护接口时返回 `403`，不能通过手动输入网址绕过页面限制。

### 7.0 当前已实现：知识条目列表
- `GET /api/v1/knowledge`

查询参数：
- `item_type`
- `category`
- `grade`
- `subject`
- `objection`
- `keyword`
- `is_active`
- `limit`

不传 `is_active` 时返回启用和停用条目；传 `true` 或 `false` 可按状态筛选。AI 推荐始终只使用启用条目。

### 7.0.1 当前已实现：创建知识条目
- `POST /api/v1/knowledge`

### 7.0.2 当前已实现：知识条目详情
- `GET /api/v1/knowledge/{knowledge_id}`

### 7.0.3 当前已实现：更新知识条目
- `PATCH /api/v1/knowledge/{knowledge_id}`

### 7.0.4 当前已实现：软删除知识条目
- `DELETE /api/v1/knowledge/{knowledge_id}`

### 7.0.5 当前已实现：获取推荐知识
- `POST /api/v1/knowledge/recommendations`

请求体示例：
```json
{
  "customer_id": "uuid",
  "followup_id": "uuid",
  "grade": "初二",
  "subject": "数学",
  "objection": "consultant_not_trusted",
  "keyword": "中等偏下",
  "limit": 5
}
```

用途：
- 根据客户画像或跟进记录推荐适合咨询师引用的话术、学科知识和心理提示。
- AI 攻单建议内部也会调用同一套匹配逻辑。

### 7.0.6 当前已实现：记录知识使用行为

- `POST /api/v1/knowledge/{knowledge_id}/usage-events`

请求体示例：

```json
{
  "event_type": "adopted",
  "customer_id": "uuid",
  "followup_id": null,
  "suggestion_id": null
}
```

用途：记录咨询师复制 `copied` 或采纳 `adopted` 知识条目的行为。

### 7.0.7 当前已实现：知识使用汇总

- `GET /api/v1/knowledge/usage-summary`

用途：按知识条目统计累计复制次数和采纳次数，供知识库后台展示。

### 7.0.8 当前已实现：知识转化效果分析

- `GET /api/v1/knowledge/effectiveness`

查询参数：

- `period`：`7d`、`30d`、`all`、`custom`，默认 `30d`。
- `start_date`、`end_date`：`period=custom` 时必填，格式 `YYYY-MM-DD`。
- `consultant_id`：主管、校长和管理员可按咨询师筛选；咨询师只能查询本人。
- `min_sample_size`：最低结果客户样本量，默认 `3`，范围 1-100。

用途：

- 统计知识条目的复制次数、采纳次数和覆盖客户数。
- 将明确采纳知识的客户与成交、流失、暂缓结果关联。
- 返回成交客户数、流失客户数、结果客户成交率和关联成交金额。
- 咨询师只能查看自己的使用效果；主管、校长和管理员可查看团队汇总。

统计口径：

- 只有 `adopted` 明确采纳事件参与成交/流失归因，单纯复制不直接算作采纳。
- 同一咨询师对同一客户、同一知识重复采纳只记录一次。
- 当前属于业务关联统计，不代表严格的因果关系。
- 每条知识返回 `sample_sufficient`，只有结果客户数达到 `min_sample_size` 才为 `true`。
- 咨询师经营复盘默认返回近 30 天知识效果摘要；主管看板返回团队累计摘要。

效果标签：

- `observe_more`：结果客户数未达到最低样本量，继续观察。
- `high_value`：样本量足够且结果客户成交率不低于 60%。
- `high_adoption_low_conversion`：采纳客户数达到最低样本量，但结果客户成交率低于 30%。
- `normal`：样本量足够，暂未进入上述重点分类。

### 7.1 语料列表
- `GET /api/v1/knowledge-assets`

查询参数建议：
- `subject`
- `grade_band`
- `knowledge_type`
- `applicable_scene`
- `keyword`

### 7.2 创建语料
- `POST /api/v1/knowledge-assets`

用途：
- 后台新增学科知识条目

### 7.3 更新语料
- `PATCH /api/v1/knowledge-assets/{asset_id}`

### 7.4 获取推荐语料
- `GET /api/v1/followups/{followup_id}/knowledge-recommendations`

用途：
- 根据本次跟进内容返回适合咨询师使用的知识素材

返回示例：
```json
{
  "items": [
    {
      "asset_id": "uuid",
      "topic_title": "初二数学为什么容易掉队",
      "summary": "适合用来解释阶段难度变化，建立专业信任"
    }
  ]
}
```

## 8. 管理看板接口

### 2026-07-14 工作台经营指标补充

`GET /api/v1/dashboard/overview` 和 `GET /api/v1/dashboard/manager` 新增：

- `weekly_appointments`：当前上海时区自然周的正式邀约汇总。
- `conversion_funnel`：客户当前阶段快照。

`weekly_appointments` 主要字段：

- `week_start`、`week_end`：本周日期范围。
- `total`：本周正式邀约总数。
- `visit_total`、`trial_total`：到访和试听/测评邀约数。
- `scheduled`、`arrived`、`completed`、`no_show`、`cancelled`、`rescheduled`：各结果状态数量。
- `result_count`：已有明确结果的邀约数，不含仍待到店的邀约。
- `success_count`：已到访与试听完成数量。
- `success_rate`：`success_count / result_count`；暂无结果时为 0。

`conversion_funnel` 固定返回七个当前阶段分组：新线索、已联系、已邀约、已到访、已试听、待成交、已成交。暂缓和流失不进入当前转化漏斗，继续在结果统计与经营复盘中查看。

说明：该漏斗是当前客户阶段数量，不是历史转化率。历史阶段趋势需要基于阶段日志另行统计。

### 2026-07-14 邀约挽回追踪补充

- `GET /api/v1/dashboard/appointment-recovery`

权限：

- `consultant_manager`
- `principal`
- `admin`

用途：

- 汇总当前状态仍为爽约、取消或改期的邀约挽回处理状态。
- 返回 `pending`、`deferred`、`resolved` 数量和明细。
- 明细包含客户、负责咨询师、原邀约状态和时间、处理备注、恢复时间。

状态口径：

- `pending`：尚未处理，或延期时间已经到期。
- `deferred`：已安排稍后处理，且恢复时间尚未到达。
- `resolved`：咨询师或管理人员已登记处理结果。

`POST /api/v1/tasks/{task_id}/resolve` 补充规则：当 `task_type` 为 `appointment_recovery` 且提交 `resolved` 时，`notes` 必填；空结果返回 `422`。

### 2026-07-14 历史转化统计补充

- `GET /api/v1/dashboard/conversion-history`

查询参数：

- `days=30`：近30天新客批次。
- `days=90`：近90天新客批次。
- 其他周期返回 `422`，防止页面和统计口径任意漂移。

权限与范围：

- 咨询师只统计本人名下客户。
- 主管、校长和管理员统计团队客户。

返回内容：

- `cohort_size`：周期内新建客户数。
- `stage_log_customer_count`、`stage_log_coverage_rate`：有阶段日志的客户数和覆盖率。
- `sample_sufficient`：当前批次是否至少有10位客户。
- `trend`：按周统计新增客户和真实发生的邀约、到访、试听、成交阶段推进。
- `stage_rates`：各里程碑到达人数、上一阶段人数、相邻阶段转化率和相对新客累计转化率。

口径说明：

- 每周推进趋势只使用 `customer_stage_logs` 中真实记录的阶段变化。
- 批次转化率使用周期内新建客户当前阶段及阶段日志中的最高阶段。
- 暂缓和流失不是正向里程碑，但会保留其结束前已经达到的最高阶段。
- 覆盖率不足时不能把趋势中的0直接解释为真实业务零转化。

### 8.1 管理首页概览
- `GET /api/v1/dashboard/overview`

用途：
- 返回总客户数、有效沟通率、阶段/抗拒点/流失原因分布和知识缺口等核心指标
- 同时返回 `weekly_review`（近 7 天）与 `monthly_review`（近 30 天）
- 周期复盘包含跟进量、有效沟通率、到访/试听意向、超期跟进客户数、流失结果、专业信任风险、高频抗拒点和建议动作

### 8.2 抗拒点分布
- `GET /api/v1/dashboard/objections`

用途：
- 查看一段时间内主抗拒点分布

### 8.3 咨询师表现看板
- `GET /api/v1/dashboard/consultants`

用途：
- 查看咨询师维度的跟进量、及时率、流失率、专业信任不足占比

### 8.4 学科知识补强建议
- `GET /api/v1/dashboard/knowledge-gaps`

用途：
- 统计高频触发的专业知识薄弱主题

## 9. 周报/月报复盘接口

### 9.1 生成复盘快照
- `POST /api/v1/reviews/snapshots`

请求体示例：
```json
{
  "period_type": "weekly",
  "period_start": "2026-06-29",
  "period_end": "2026-07-05",
  "scope_type": "global"
}
```

用途：
- 手动或定时生成周报/月报分析结果

### 9.2 查看复盘列表
- `GET /api/v1/reviews/snapshots`

### 9.3 查看单个复盘详情
- `GET /api/v1/reviews/snapshots/{snapshot_id}`

用途：
- 展示本周、本月流失原因、执行短板、知识补强建议

## 10. 统一返回与错误处理建议

### 10.1 成功返回
建议统一格式：
```json
{
  "code": 0,
  "message": "ok",
  "data": {}
}
```

### 10.2 失败返回
```json
{
  "code": 4001,
  "message": "关键字段缺失：next_followup_at",
  "data": null
}
```

### 10.3 常见错误场景
- 未登录或 Token 过期
- 权限不足
- 客户不存在
- 跟进记录不存在
- 必填字段缺失
- 无效沟通却请求 AI 推理

## 11. 权限控制建议

### 咨询师
- 可创建和查看自己的客户
- 可创建和查看自己的跟进
- 可查看自己的 AI 建议和推荐语料

### 咨询主管
- 可查看团队客户和团队看板
- 可查看团队复盘报告

### 校长/管理员
- 可查看全局数据
- 可管理语料和系统配置

## 12. 第一版开发优先级建议

### P0 必做
- 登录
- 当前用户信息
- 创建客户
- 客户列表/详情
- 创建跟进记录
- 跟进列表/详情
- 生成 AI 建议

### P1 推荐
- 自然语言预解析
- 阶段流转日志
- 推荐语料
- 管理概览看板

### P2 后续增强
- 月度复盘快照
- 学科知识缺口诊断
- 飞书登录和机器人通知

## 13. 当前结论
如果按这套接口做，MVP 第一版已经可以形成一个完整闭环：

1. 咨询师录入客户
2. 咨询师记录跟进
3. 系统根据规则决定是否调用 AI
4. AI 输出推进建议和知识补充
5. 管理者查看过程数据和复盘结果

下一步就可以正式进入项目脚手架搭建和数据库模型编码。

## 2026-07-10 飞书集成准备接口补充

### 飞书 OAuth 配置
- `GET /api/v1/auth/feishu/config`

用途：
- 返回当前飞书免登是否可用、授权地址和回调地址。
- 不返回 App Secret、访问令牌或其他敏感配置。

### 飞书授权码登录
- `POST /api/v1/auth/feishu/login`

用途：
- 使用飞书一次性授权码在服务端换取当前飞书身份。
- 只允许已绑定、在职且拥有有效工作空间的成员换取系统登录 token。
- 默认禁止只提交 `open_id` 或 `union_id` 直接登录，避免身份冒用。

请求体示例：
```json
{
  "code": "一次性飞书授权码"
}
```

返回：
- 与账号密码登录一致，返回 `access_token`、`token_type` 和当前用户信息。
- 飞书 `user_access_token` 不会返回前端。

### 用户列表
- `GET /api/v1/users`

用途：
- 主管、校长、管理员查看系统用户列表。
- 用于后续飞书账号绑定维护页、团队权限配置和组织通讯录同步。

权限：
- `consultant_manager`
- `principal`
- `admin`

### 更新用户飞书绑定
- `PATCH /api/v1/users/{user_id}/feishu-binding`

用途：
- 为指定用户维护 `feishu_open_id` 和 `feishu_union_id`。
- 后续可接到管理后台或飞书通讯录同步任务。

请求体示例：
```json
{
  "feishu_open_id": "ou_demo_manager",
  "feishu_union_id": "on_demo_manager"
}
```

权限：
- `consultant_manager`
- `principal`
- `admin`

### 当前用户信息
- `GET /api/v1/users/me`

用途：
- 获取当前 token 对应的用户资料、角色和飞书绑定信息。

## 2026-07-15 员工账号管理接口

### 新增员工账号

- `POST /api/v1/users`
- 必填：`name`、`mobile`、`role`、`password`。
- 可选：`email`、`feishu_open_id`、`feishu_union_id`。
- 初始密码长度为 8 至 72 个字符。
- 手机号、邮箱、飞书 open_id 和 union_id 不能与其他账号重复。

### 编辑员工账号

- `PATCH /api/v1/users/{user_id}`
- 支持姓名、手机号、邮箱、角色、状态和飞书绑定。
- 员工账号不物理删除，离职或暂停使用时改为 `inactive`。
- 当前登录用户不能停用自己，也不能修改自己的角色。

### 重置登录密码

- `POST /api/v1/users/{user_id}/reset-password`
- 请求体：`new_password`。
- 新密码写入后立即生效，不返回密码或密码摘要。

### 角色管理边界

- 管理员：可管理全部角色。
- 校长：可管理主管和咨询师。
- 主管：只可管理咨询师。
- 咨询师：无员工账号管理权限。
- 停用账号后，密码登录、飞书绑定登录和已有 Bearer Token 均返回 403。

说明：
- `/api/v1/auth/login` 会在登录返回体里直接带 `user`，页面初始化可优先复用登录返回值；刷新页面或重新校验身份时使用 `/api/v1/users/me`。

## 2026-07-13 数据质量检查接口补充

### 客户与跟进数据质量报告

- `GET /api/v1/dashboard/data-quality`

查询参数：

- `consultant_id`：可选。管理角色按咨询师筛选；咨询师只能查询本人。
- `stale_days`：阶段停滞天数，默认 14 天，可设置 7 至 90 天。

当前检查内容：

- 客户已进入成交、流失或暂缓阶段，但没有结果档案。
- 客户阶段与已登记结果不一致。
- 客户缺少当前阶段需要的学生姓名、学校、成绩、学习现状、目标校区或距离信息。
- 活跃客户创建满 3 天仍没有跟进记录。
- 最近跟进缺少沟通摘要、下一步动作或下次跟进时间。
- 活跃客户在指定天数内没有新跟进，且阶段没有推进。

返回内容：

- 问题总数、高优问题数和受影响客户数。
- 缺结果、客户资料、跟进质量、阶段停滞分类数量。
- 每条问题对应的客户、严重程度、原因、建议动作和最近跟进时间。

联动说明：

- `/api/v1/dashboard/overview` 已增加当前咨询师的 `data_quality` 摘要。
- `/api/v1/dashboard/manager` 已增加团队 `data_quality` 摘要，并在每位咨询师数据中增加问题数和缺结果数。

## 2026-07-15 客户资料完整度接口

### 查询单个客户当前阶段资料完整度

- `GET /api/v1/customers/{customer_id}/profile-completeness`

权限：

- 咨询师只能查看本人客户。
- 主管、校长和管理员可查看全部客户。

阶段规则：

- 所有阶段建议填写学生姓名。
- 已建立有效联系后，增加当前学校、成绩层级、学习现状和目标课程类型。
- 已邀约及后续阶段，增加目标校区和距离校区。
- 规则用于提醒，不阻止跟进保存；资料保存后完整度和数据质量问题会自动更新。

返回内容：

- 当前阶段、必填建议数、已完成数、缺失数和完整度比例。
- 完整、部分缺失或需要关注状态。
- 每个缺失字段的字段名、中文标签和补充原因。

## 2026-07-13 跟进安全保存与无效沟通补充

### 跟进联系结果校验

- `POST /api/v1/followups`

规则：

- `is_valid_contact=true` 时，`invalid_reason` 必须为空。
- `is_valid_contact=false` 时，必须填写 `invalid_reason`。
- 无效原因支持无人接听、拒接、接通后挂断、号码无效和稍后联系。
- 无效沟通仍需填写明确的 `next_action` 和 `next_followup_at`，用于生成下一次工作安排。
- 有效沟通保存后，若 `stage_at_followup` 与客户当前阶段不同，系统自动更新 `customers.current_stage` 并写入阶段变化日志。
- 无效沟通不修改客户当前阶段。
- 普通跟进不能把阶段直接设置为成交、流失或暂缓；这三类状态必须通过客户结果登记接口完成。
- 当前已成交或已流失的客户，普通有效跟进不能改回其他阶段；需要修正时必须先通过客户详情修改正式结果，避免阶段、任务和复盘相互冲突。
- 跟进导致阶段或下次时间变化后，原动态任务可能退出实时待办；任务处理接口仍可按原任务编号补记完成结果。

### 同一次提交防重复

- 跟进工作台为每次保存生成内部提交标识。
- 如果网络中断或后续步骤失败，相同提交标识再次调用时返回原跟进记录，不新增重复记录。
- 跟进保存、AI 建议生成和任务完成在页面上分别反馈；AI 或任务失败只重试对应步骤。

### 按最近有效跟进刷新 AI 建议

- `POST /api/v1/ai/followups/{followup_id}/suggestions`
- 客户补齐或修改资料后可再次调用，系统为原跟进生成一条新建议，不新增跟进记录。
- 有效建议至少要求客户已填写年级和意向科目，并且来源跟进属于有效沟通。
- 建议保存生成时的年级、科目、学校、成绩层级和目标课程类型，页面发现画像变化后不继续展示旧建议。
- 目标课程类型未确认或为待评估时，知识和模型建议不得擅自使用一对一、班课、小班或大班等具体说法。

### 客户池重点提醒与任务同步

- `GET /api/v1/followups/today-priorities`
- 返回的 `task_id`、`task_type` 与 `GET /api/v1/tasks` 使用同一来源。
- 任务被完成或延期后，相同任务不再作为客户池重点提醒重复出现。
- 成交客户使用 `weekly_maintenance` 周维护任务；本周已有维护跟进后不再生成。
- 成交前的报价/收单沟通不计为成交后维护；成交后的未接通、拒接等无效触达也不会关闭维护任务。
- 首次维护截止时间按正式成交结果登记后一周计算，后续按自然周生成。

### 正式结果与周/月复盘同步

- `weekly_review` 和 `monthly_review` 的 `lost_count`、`loss_reason_distribution` 读取 `customer_conversion_outcomes` 正式结果档案。
- 普通跟进中的旧结果字段只保留历史兼容，不再作为当前流失统计的主数据源。
- 当前阶段为成交、流失或暂缓的客户不会因结束前遗留的下次跟进时间被计入超期未跟进。
- 修改正式结果时，服务端会清空与新结果无关的成交、流失或暂缓字段，并在操作审计中记录修改前后的结果状态。

### 已流失客户重新激活

- `POST /api/v1/customers/{customer_id}/reactivate`
- 仅当前正式结果为 `lost` 且 `can_reactivate=true` 的客户可调用；否则返回 `422`。
- 请求必须填写重新激活原因，目标阶段只允许 `first_contact` 或 `contacted_wait_invite`。
- 成功后原流失结果写入历史档案，当前结果清空，客户进入所选正常转化阶段，并记录阶段日志和关键操作审计。
- 系统生成 `lost_reactivation` 任务，要求 24 小时内完成有效沟通；该任务不能直接标记完成，未接通等无效触达也不关闭，有效跟进后自动关闭。
- `GET /api/v1/customers/{customer_id}/outcome-history` 返回该客户已归档的历史结果和重新激活信息。
- 周/月复盘同时读取当前正式结果和历史结果；历史流失仍按原结果更新时间统计，不因重新激活而消失。

## 2026-07-15 飞书通知中心接口

以下接口仅限主管、校长和管理员。通知默认处于 `preview` 安全模式，不会调用飞书开放平台。

### 查询飞书配置状态

- `GET /api/v1/notifications/config`
- 返回当前模式、App ID/Secret 是否已配置、是否具备真实发送条件和交互卡片条件，不返回密钥原文。

### 生成通知预览

- `POST /api/v1/notifications/preview`
- 请求体 `scenes` 可选择 `overdue_followup`、`appointment_reminder`、`appointment_recovery`、`manager_daily_report`。
- 逾期和挽回复用任务中心实时判断，邀约前提醒读取未来 24 小时正式邀约，主管日报复用团队看板指标。
- 返回接收人、消息正文、业务来源、飞书绑定状态、无法发送原因、`message_type` 和 `action_url`，不写发送记录。
- 有有效业务网址时 `message_type=interactive`，卡片按钮分别进入任务筛选、邀约日历或主管看板；否则降级为 `text`。

### 记录预览或确认发送

- `POST /api/v1/notifications/dispatch`
- `confirm_live=false`：仅记录本次预览，不请求飞书。
- `confirm_live=true`：只有 `FEISHU_NOTIFICATION_MODE=live` 且 App ID/Secret 均已配置时才允许请求飞书。
- 真实发送优先使用 `interactive` 消息卡片；缺少有效 `APP_PUBLIC_BASE_URL` 和 OAuth 回调域名时自动发送原文本。
- 真实发送按 `dedupe_key` 去重；缺少真实 `open_id`、重复发送、飞书错误都会保留明确状态和原因。

### 查询发送记录

- `GET /api/v1/notifications/deliveries?limit=100`
- 返回 `preview`、`sent`、`failed`、`skipped` 状态及飞书消息编号、错误原因和时间。

## 2026-07-29 飞书正式邀约日历同步

以下接口只允许主管、校长和管理员使用。系统邀约先保存，再由独立同步记录调用飞书，外部接口失败不会回滚业务数据。

### 查询日历同步配置

- `GET /api/v1/calendar-sync/config`
- 返回日历模式、凭证状态、共享日历绑定情况及待处理、成功、失败数量，不返回 App Secret。

### 预览或执行同步

- `POST /api/v1/calendar-sync/run`
- `confirm_live=false`：补齐历史正式邀约的待同步记录并返回预览，不调用飞书。
- `confirm_live=true`：仅当 `FEISHU_CALENDAR_MODE=live` 且 App ID/Secret 已配置时执行。
- `include_failed=true` 时同时重试失败记录；`limit` 单次最多 300 条。
- `appointment_ids` 可限制本次只同步指定邀约，用于首次单条验收和定向重试。
- 创建日程使用“系统邀约编号 + 当前负责人”作为幂等键；改期和结果更新同一日程，负责人交接时为新负责人重建日程。

### 查询同步记录

- `GET /api/v1/calendar-sync/records?limit=100`
- 返回邀约编号、同步状态、日历与日程编号、当前参与人、尝试次数、失败原因和时间。
- 日程内容不包含电话、学校、成绩、抗拒点、沟通记录和结果备注。

## 2026-07-15 知识审核发布与文件导入接口

以下维护接口仅限主管、校长和管理员。咨询师只能读取已发布且启用的知识。

### 文件导入预览与确认

- `GET /api/v1/knowledge/import/template?format=md|csv|xlsx`
- `POST /api/v1/knowledge/import/file-preview`
- `POST /api/v1/knowledge/import/file-apply`
- 模板接口返回带字段表头和两条有效示例的下载文件；下载权限与知识维护权限一致。
- 使用 `multipart/form-data` 上传 `file`，支持 `.md`、`.csv` 和 `.xlsx`，单个文件不超过 5 MB。
- 预览返回可新增、重复跳过、格式错误、需人工确认数量及每条原因。
- 同类型同标题会直接跳过；标题疑似相似时只提示，不自动合并或删除。
- 结果保证、不当承诺、促销催促和来源缺失会产生合规提示，不自动阻断导入。
- 相似与合规提示会写入条目的审核说明，避免预览后丢失。
- 确认导入会创建导入批次，合格条目进入 `pending_review` 且不参与 AI 推荐。
- 内置种子资料继续使用 `/import/seed-preview` 和 `/import/seed-apply`，确认后同样进入待审核区。

必要字段：

- 标题、知识类型、分类。
- 正文、策略、话术、沟通要点、诊断问题或推荐动作至少一项。
- 优先级仅支持 `P0`、`P1`、`P2`。

### 审核队列与审核决定

- `GET /api/v1/knowledge/review/queue`
- 可按 `review_status`、`batch_id` 筛选。
- `POST /api/v1/knowledge/review/{knowledge_id}/decision`
- `decision` 支持 `approve`、`request_changes`、`reject`。
- 要求修改或驳回时必须填写 `notes`。

### 发布知识

- `POST /api/v1/knowledge/review/publish`
- 可传 `knowledge_ids` 发布选中条目，或传 `batch_id` 发布该批次中所有已通过条目。
- 只有 `approved` 条目可以发布；发布后变为 `published` 并启用 AI 推荐。
- 已发布条目发生实质修改后会自动回到 `pending_review`，发布前停止 AI 推荐。

### 导入批次与撤回

- `GET /api/v1/knowledge/import/batches`
- `POST /api/v1/knowledge/import/batches/{batch_id}/revert`
- 整批撤回会把本批条目标记为 `archived` 并停止推荐，不删除历史复制、采纳和客户结果数据。

### 知识版本历史与安全恢复

- `GET /api/v1/knowledge/{knowledge_id}/versions?limit=100`
- 按版本号从新到旧返回操作类型、操作人、业务快照、说明和时间。
- `POST /api/v1/knowledge/{knowledge_id}/versions/{version_number}/restore`
- 请求体必须包含 `reason`，用于说明恢复原因并写入版本记录和操作审计。
- 仅主管、校长和管理员可查询或恢复，咨询师无权读取历史版本。
- 恢复不会直接重新发布：当前条目会强制变为 `pending_review` 且停止推荐，重新审核发布后才可供咨询师和 AI 使用。

## 2026-07-15 系统状态、错误与操作审计接口

以下接口只允许管理员访问，主管、校长和咨询师均返回 403。接口不会返回环境变量原文、密码、Token 或飞书密钥。

### 查询系统状态

- `GET /api/v1/system/status`
- 检查数据库连接、登录密钥、调试模式、数据库类型、飞书通知和 AI 模型配置。
- 返回 `ok`、`warning` 或 `error` 及可执行的中文说明。
- 当 `APP_ENV=production` 时，默认/过短密钥、调试模式、SQLite 或已开启但不完整的外部配置会阻止服务启动。

### 查询关键操作记录

- `GET /api/v1/system/audit-logs?limit=100&action=...&entity_type=...`
- 返回操作类型、业务对象、操作账号、摘要、必要状态变化和时间。
- 当前覆盖员工账号变更、知识审核/发布/批次撤回和客户结果登记。

### 查询未处理错误

- `GET /api/v1/system/errors?limit=100`
- 返回错误编号、请求编号、请求方法、接口路径、账号、错误类型和安全提示。
- 所有 HTTP 响应均增加 `X-Request-ID`；未处理异常返回 500、`error_id` 和安全提示，不返回异常原文。

## 2026-07-15 客户 Excel/CSV 智能导入接口

### 下载客户导入模板

- `GET /api/v1/customers/import/template?format=xlsx|csv`
- 咨询师及管理角色均可下载，模板包含客户常用字段和两条示例。

### 预览客户文件

- `POST /api/v1/customers/import/preview`
- 使用 `multipart/form-data` 上传 `file`，管理角色同时传 `owner_id`，可选传 `column_mapping` JSON。
- `import_history=true` 时迁移横向历史，`history_start_year` 指定无年份记录的起始年份；两项设置均绑定预览凭证。
- 支持 `.xlsx`、`.csv`，最大 5 MB、最多 2000 个数据行。
- 返回自动字段对应、未使用列、可导入/跳过/错误/需核对数量、历史记录数、无日期历史数和前 300 行明细。
- 返回 30 分钟有效的 `preview_token`，绑定文件校验值、负责人和最终字段对应。

### 生成本地脱敏分析包

- `POST /api/v1/customers/import/privacy-preview`
- 使用 `multipart/form-data` 上传 `file`，仅在本机或机构服务器解析，不调用外部模型。
- 返回本地原列名与对外安全描述的对照，以及只含列编号、通用语义、数据形态、统计量和合成样例的 `ai_payload`。
- `ai_payload` 不包含源文件名、原始单元格值、姓名、完整电话、学校名称或跟进原文。
- 后续模型接入只能使用该载荷，不能将上传文件或本地列名对照直接传给外部服务。

### 确认导入客户池

- `POST /api/v1/customers/import/apply`
- 必须重新上传相同文件，并提交预览后的 `column_mapping` 和 `preview_token`。
- 文件、负责人、字段对应、历史导入开关或起始年份发生变化，凭证过期/伪造，或同一凭证重复确认时返回 422，要求重新预览。
- 咨询师传入其他负责人会被忽略并强制归属本人；主管需指定有效咨询师，校长或机构所有者可选择本人或有效咨询师。
- 合格行写入现有 `customers` 表，导入后立即参与客户池、详情、跟进、日历、任务和资料质量流程。
- 勾选迁移的历史写入独立历史表，只展示在客户时间线，不触发阶段、任务、预约、提醒或 AI。

### 查询客户导入历史

- `GET /api/v1/customers/{customer_id}/imported-followups`
- 返回该客户的历史原文、推断日期、日期准确度、顺序和负责咨询师。
- 咨询师只能读取本人客户；管理角色按现有客户权限读取。

### 查询导入批次和逐行结果

- `GET /api/v1/customers/import/batches?limit=50`
- `GET /api/v1/customers/import/batches/{batch_id}/records`
- 咨询师只能查看本人发起的批次，管理角色可查看全部批次。
- 逐行结果不重复返回 Excel 原始内容，只返回行号、状态、原因、提示和创建后的客户编号。

### 安全撤回导入批次

- `POST /api/v1/customers/import/batches/{batch_id}/revert`
- 未产生后续业务记录且仍为新线索的客户执行软删除。
- 已产生跟进、邀约、任务、知识使用、阶段变化或成交/流失/暂缓结果的客户保留，并返回保留数量和客户编号。
- 导入与撤回均写入关键操作审计。

## 2026-07-16 客户负责人转交接口

### 转交客户负责人

- `POST /api/v1/customers/{customer_id}/transfer-owner`
- 仅主管、校长和管理员可操作；目标账号必须是启用中的咨询师，不能与当前负责人相同。
- 请求包含 `to_owner_id` 和转交原因 `reason`，操作写入负责人转交记录和关键操作审计。
- 客户已有跟进、结果和导入历史保留原作者；新负责人可连续查看，但不能修改原咨询师的历史跟进。
- `scheduled`、`rescheduled` 状态的正式邀约转给新负责人继续处理；已结束邀约保留原负责人且不可由新负责人改写。
- 绑定该客户、仍为待处理或延期状态、且原本分配给旧负责人的手工任务同步转给新负责人。
- 咨询师的客户、跟进、邀约、AI 建议和任务列表均按客户当前负责人过滤，转交后旧负责人失去访问权，新负责人立即接续。

### 批量分配主管资源池客户

- `POST /api/v1/customers/actions/bulk-transfer-owner`
- 请求包含 `customer_ids`、`to_owner_id` 和统一分配原因 `reason`，每批最多 100 位客户。
- 仅允许分配当前账号拥有分配权限的主管资源池客户，目标必须是当前工作空间启用中的咨询师。
- 服务端先校验整批客户和目标咨询师，再在同一事务中完成转交；任一客户无权、失效或目标不可用时整批回滚。
- 每位客户分别保留负责人转交记录和操作审计，未完成任务及未来有效邀约按现有单客户规则迁移。

## 2026-07-28 离职交接台账接口

### 查询交接批次

- `GET /api/v1/users/offboarding-handoffs?limit=50`
- 主管只能查看由本人资源池接收的交接；校长、管理员和机构所有者查看当前机构全部批次。
- 返回离职成员、接收主管、操作人、客户数、未完成任务数、未来有效邀约数和交接时间。

### 查询逐客户明细

- `GET /api/v1/users/offboarding-handoffs/{handoff_id}`
- 返回每位客户离职时阶段、原负责人、离职时接收主管、迁移任务和邀约数量。
- 同时读取客户当前阶段、当前负责人和当前资源池归属，客户重新分配后无需修改离职快照。
- 无权访问其他主管或其他工作空间批次时返回 404，避免泄露批次是否存在。

### 停用原子性

- 咨询师停用、批次生成、客户进入主管资源池、未完成任务和未来邀约迁移在同一事务执行。
- 任一客户迁移失败时整批回滚，不产生部分交接或已完成台账。

## 2026-07-29 飞书多维表格轻量 CRM 投影

### 预览脱敏投影

- `GET /api/v1/bitable-sync/preview`
- 仅主管、校长、管理员和工作空间所有者可调用；咨询师返回 403。
- 返回客户推进、正式邀约、待办风险三张表的字段定义和记录。
- `source_of_truth=system_database`、`writeback_enabled=false`，当前只生成预览，不调用飞书。
- 投影不包含家长/学生姓名、手机号、微信、学校、成绩、学习情况原文、抗拒点、沟通记录、AI 建议原文、邀约备注或手工任务描述。
- 记录使用稳定客户、邀约和任务代号串联，数据继续受当前工作空间隔离。

### 配置状态

- `GET /api/v1/bitable-sync/config`
- 返回应用身份配置、当前工作空间是否已绑定、三张数据表编号、最近刷新时间和失败原因。
- 不返回 App Secret。

### 初始化三张表

- `POST /api/v1/bitable-sync/setup`
- 仅主管、校长、管理员和工作空间所有者可调用。
- `confirm_live=true`：显式确认调用飞书。
- `existing_app_token`：可选；用于复用已经验收的应用自有 Base。当前工作空间已绑定其他 Base 时禁止直接替换。
- 初始化“客户推进、正式邀约、待办风险”三张表，并将当前用户添加为只读协作者。
- 绑定按工作空间隔离，不同机构不能复用同一条本地绑定记录。

### 幂等刷新

- `POST /api/v1/bitable-sync/refresh`
- `data_mode=synthetic`：只写固定合成记录，用于权限和字段验收。
- `data_mode=workspace_projection`：写当前工作空间脱敏投影，必须同时提交 `confirm_masked_projection=true`。
- 重复刷新按稳定主键更新原记录；缺失记录批量新增，过期或空白记录批量删除。
- 飞书失败会标记绑定失败并保留原因，不改变客户、任务、邀约或结果。
