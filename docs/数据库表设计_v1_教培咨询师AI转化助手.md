# 教培咨询师 AI 转化助手数据库表设计 v1

## 2026-07-24 当前已实现补充：工作空间与成员关系

### `workspaces`

- `workspace_id` UUID PK
- `name` VARCHAR(100)
- `workspace_type`：`personal`、`team`
- `status`：`active`、`inactive`

### `workspace_memberships`

- `membership_id` UUID PK
- `workspace_id`、`user_id` 唯一组合
- `role`：当前空间内角色
- `status`：当前空间内启用状态
- `is_owner`：是否机构所有者
- `supervisor_user_id`：咨询师直属主管

### `workspace_invitations`

- `invitation_id` UUID PK
- `workspace_id`：目标团队工作空间
- `mobile`：受邀手机号
- `role`：加入团队后的角色
- `supervisor_user_id`：咨询师加入后的直属主管，其他角色为空
- `token_hash`：一次性邀请码的 SHA-256，不保存原文
- `status`：`pending`、`accepted`、`revoked`、`expired`
- `invited_by`、`accepted_by`
- `expires_at`、`accepted_at`
- `created_at`、`updated_at`

关键规则：
- 邀请记录按工作空间隔离。
- 同一团队、同一手机号只能存在一条尚未过期的待接受邀请。
- 接受或撤销后的邀请码不能再次使用。

### 机构作用域字段

- `customers` 增加 `workspace_id`、`pool_manager_id`。
- `manual_tasks`、`customer_import_batches`、`notification_deliveries`、`knowledge_import_batches`、`knowledge_usage_events` 增加非空 `workspace_id`。
- `knowledge_items` 增加可空 `workspace_id` 和 `is_global_default`；平台默认知识不属于单个机构，机构知识必须带机构编号。
- 资源池客户仍由主管作为 `owner_id` 持有，同时 `pool_manager_id` 指向该主管；分配后清空 `pool_manager_id`。

## 2026-07-18 当前已实现补充：`customer_appointment_changes` 邀约变更历史表

用途：以只追加方式保存正式邀约每次时间、状态和结果备注变化，支持改期复盘和重复异常任务区分。

字段：
- `change_id` UUID PK
- `appointment_id` UUID NOT NULL FK -> customer_appointments.appointment_id
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `changed_by` UUID NOT NULL FK -> users.user_id
- `change_type` VARCHAR(40) NOT NULL：`rescheduled`、`time_changed`、`status_changed`、`notes_updated`
- `from_status`、`to_status` ENUM NOT NULL
- `from_scheduled_at`、`to_scheduled_at` TIMESTAMP NOT NULL
- `from_result_notes`、`to_result_notes` TEXT NULL
- `changed_at` TIMESTAMP NOT NULL

关键说明：
- 当前值继续由 `customer_appointments` 承载，历史表不参与覆盖当前状态。
- 每次实际变更追加一条记录；完全相同的重复提交不增加历史。
- `changed_at` 使用微秒精度，保证连续操作仍能按真实顺序展示。

## 2026-07-10 当前已实现补充：`customer_appointments` 邀约记录表

用途：保存到访、试听等正式邀约，以及爽约、取消、改期、到访、试听完成等实际结果。

字段：
- `appointment_id` UUID PK
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `consultant_id` UUID NOT NULL FK -> users.user_id
- `source_followup_id` UUID NULL FK -> customer_followups.followup_id
- `appointment_type` ENUM NOT NULL：`visit`、`trial`
- `scheduled_at` TIMESTAMP NOT NULL
- `status` ENUM NOT NULL：`scheduled`、`arrived`、`completed`、`no_show`、`cancelled`、`rescheduled`
- `result_notes` TEXT NULL
- `rescheduled_to` TIMESTAMP NULL
- `next_followup_at` TIMESTAMP NULL
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 跟进工作台保存到访/试听计划时，会通过 `source_followup_id` 关联来源跟进并创建正式邀约。
- `contacted_wait_trial` 表示沟通后直接预约试听/测评，保存后创建 `trial` 正式邀约，不要求先经过普通到访阶段。
- 日历登记 `arrived` 会推进客户阶段到 `visited_wait_trial`。
- 日历登记 `completed` 且类型为 `trial` 时，会推进客户阶段到 `trial_wait_plan`。
- 爽约、取消、改期暂不直接进入流失，后续适合进入任务中心继续跟进。
- 客户详情读取 `customer_appointment_changes`，按时间分别展示“已到访”“试听完成”等状态变化，不用最终状态覆盖过程历史。

## 2026-07-10 当前已实现补充：`customer_task_resolutions` 任务处理记录表

用途：记录自动生成任务被谁处理、处理状态、备注和稍后恢复时间。

字段：
- `resolution_id` UUID PK
- `task_id` VARCHAR(180) NOT NULL
- `task_type` VARCHAR(80) NOT NULL
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `source_id` UUID NULL
- `status` ENUM NOT NULL：`resolved`、`deferred`
- `notes` TEXT NULL
- `resume_at` TIMESTAMP NULL
- `resolved_by` UUID NOT NULL FK -> users.user_id
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 任务本身仍由客户阶段、跟进计划和邀约结果实时生成。
- `resolved` 状态会隐藏对应任务。
- `deferred` 状态会在 `resume_at` 到期前隐藏对应任务，到期后重新显示。

## 2026-07-11 当前已实现补充：`manual_tasks` 手动/下发任务表

用途：记录咨询师自建杂项任务，以及主管、校长、管理员下发给咨询师的任务。该表用于承载无法从客户跟进自动推导出来的待办。

字段：
- `task_id` UUID PK
- `title` VARCHAR(120) NOT NULL
- `description` TEXT NULL
- `priority` ENUM NOT NULL：`low`、`medium`、`high`
- `status` ENUM NOT NULL：`pending`、`resolved`、`deferred`、`cancelled`
- `due_at` DATETIME NOT NULL
- `assigned_to` UUID NOT NULL FK -> users.user_id
- `created_by` UUID NOT NULL FK -> users.user_id
- `customer_id` UUID NULL FK -> customers.customer_id
- `completed_at` DATETIME NULL
- `completed_by` UUID NULL FK -> users.user_id
- `deferred_until` DATETIME NULL
- `notes` TEXT NULL
- `created_at` DATETIME
- `updated_at` DATETIME

关键说明：
- `customer_id` 可为空，用于支持不绑定客户的杂项待办。
- 咨询师只能给自己创建/处理任务；主管、校长、管理员可给其他咨询师下发或改派任务。
- 手动任务会合并进入 `/api/v1/tasks`，并展示在首页今日任务、任务中心和待办日历中。

## 1. 文档目的
这份文档把前面的 PRD 和 SOP 翻译成后端可开发的数据结构，目标是：

- 支撑咨询师转化主流程
- 支撑 AI 建议与学科语料推荐
- 支撑周报/月报复盘
- 支撑飞书接入预留

当前版本以 `MVP 第一版` 为准，优先保证结构清晰、可落地、便于后续扩展。

## 2. 数据库选型建议
- 数据库：PostgreSQL
- ORM：SQLAlchemy 2.0
- 向量能力：pgvector
- 主键类型：UUID
- 时间字段：统一使用 `created_at`、`updated_at`

原因：
- PostgreSQL 适合结构化业务数据。
- JSONB 适合存 AI 输出和灵活扩展字段。
- pgvector 方便后续做知识语料检索和相似问题匹配。

## 3. 核心实体总览
MVP 建议至少包含以下 8 张核心表：

1. `users` 用户表
2. `customers` 客户表
3. `customer_followups` 跟进记录表
4. `ai_suggestions` AI 建议表
5. `subject_knowledge_assets` 学科知识语料表
6. `followup_knowledge_links` 跟进与语料关联表
7. `customer_stage_logs` 客户阶段流转表
8. `monthly_review_snapshots` 月度复盘快照表

当前 MVP 已先实现统一知识条目表 `knowledge_items`，用于同时承载销售话术、学科知识、学生心理和启发案例。后续如果数据量和检索复杂度上升，可再拆回更细的语料表和关联表。

说明：
- 如果后续需要更强的枚举治理，可以再拆字典表。
- 第一版优先使用 `Enum + 约束`，开发效率更高。

## 4. 表设计明细

### 4.1 `users` 用户表
用途：存储系统用户和角色信息。

建议字段：
- `user_id` UUID PK
- `name` VARCHAR(50) NOT NULL
- `mobile` VARCHAR(30) NULL
- `email` VARCHAR(100) NULL
- `role` ENUM NOT NULL
  - `principal`
  - `consultant_manager`
  - `consultant`
  - `admin`
- `status` ENUM NOT NULL
  - `active`
  - `inactive`
- `feishu_open_id` VARCHAR(100) NULL
- `feishu_union_id` VARCHAR(100) NULL
- `password_hash` VARCHAR(255) NULL
- `last_login_at` TIMESTAMP NULL
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 飞书接入后可优先使用 `feishu_open_id` 做账号映射。
- 如果后续只走飞书免密登录，也可以逐步弱化 `password_hash`。

### 4.2 `customers` 客户表
用途：存储客户主档案和当前转化状态。

建议字段：
- `customer_id` UUID PK
- `parent_name` VARCHAR(50) NOT NULL
- `student_name` VARCHAR(50) NULL
- `student_grade` VARCHAR(20) NOT NULL
- `intent_subject` VARCHAR(50) NOT NULL
- `target_course_type` VARCHAR(30) NULL
  - `group_class`：班课
  - `one_to_one`：一对一
  - `undecided`：待评估班型
- `lead_source` ENUM NOT NULL
  - `ad_lead`
  - `walk_in`
  - `parent_referral`
  - `student_referral`
  - `campus_event`
  - `private_domain`
  - `other`
- `phone` VARCHAR(30) NOT NULL
- `wechat_id` VARCHAR(100) NULL
- `campus_name` VARCHAR(100) NULL
- `distance_km` NUMERIC(6,2) NULL
- `current_school` VARCHAR(100) NULL
- `current_score_level` VARCHAR(50) NULL
- `current_learning_status` TEXT NULL
- `has_previous_tutoring` BOOLEAN NOT NULL DEFAULT FALSE
- `is_learning_elsewhere` BOOLEAN NOT NULL DEFAULT FALSE
- `current_stage` ENUM NOT NULL
  - `new_lead`
  - `first_contact`
  - `contacted_wait_invite`
  - `invited_wait_visit`
  - `visited_wait_trial`
  - `trial_wait_plan`
  - `quoted_wait_close`
  - `won`
  - `paused`
  - `lost`
- `owner_id` UUID NOT NULL FK -> users.user_id
- `is_deleted` BOOLEAN NOT NULL DEFAULT FALSE
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- `customers` 存当前状态。
- 阶段历史不要直接覆盖，应写入阶段日志表。

### 4.3 `customer_conversion_outcomes` 客户转化结果表
用途：保存客户当前最终结果，避免成交、流失信息只散落在单次跟进记录里。

字段：
- `outcome_id` UUID PK
- `customer_id` UUID NOT NULL UNIQUE FK -> customers.customer_id
- `status` ENUM NOT NULL
  - `won`
  - `lost`
  - `paused`
- `course_name` VARCHAR(120) NULL
- `deal_amount` NUMERIC(12,2) NULL
- `lesson_hours` NUMERIC(8,2) NULL
- `loss_reason` VARCHAR(200) NULL
- `can_reactivate` BOOLEAN NULL
- `pause_until` VARCHAR(30) NULL
- `notes` TEXT NULL
- `recorded_by` UUID NOT NULL FK -> users.user_id
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 一个客户只保留一份当前结果档案，可再次修改。
- 每次结果状态变化同时更新 `customers.current_stage` 并写入阶段日志。

#### `customer_conversion_outcome_history` 客户历史结果表

用途：已流失客户重新激活时，保留原正式结果和重新激活依据，避免当前机会重新开启后丢失历史复盘数据。

当前字段：
- `history_id` UUID PK
- `original_outcome_id` UUID NOT NULL INDEX
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- 原结果字段：`status`、`course_name`、`deal_amount`、`lesson_hours`、`loss_reason`、`can_reactivate`、`pause_until`、`notes`、`recorded_by`
- `outcome_created_at`、`outcome_updated_at` TIMESTAMP NOT NULL：保留原结果时间口径
- `reactivated_by` UUID NOT NULL FK -> users.user_id
- `reactivated_to_stage` VARCHAR NOT NULL
- `reactivation_reason` VARCHAR NOT NULL
- `reactivated_at` TIMESTAMP NOT NULL

关键说明：
- 历史表只追加，不作为客户当前结果；当前结果仍由 `customer_conversion_outcomes` 维护。
- 重新激活后，周/月流失复盘继续按 `outcome_updated_at` 统计原流失结果。
- 当前只归档明确执行“重新激活”的流失结果；普通结果纠错不会制造一条历史流失。

### 4.4 `customer_followups` 跟进记录表
用途：存储每一次电话、微信、到店等跟进行为，是最核心的业务表。

建议字段：
- `followup_id` UUID PK
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `consultant_id` UUID NOT NULL FK -> users.user_id
- `followup_time` TIMESTAMP NOT NULL
- `channel` ENUM NOT NULL
  - `phone`
  - `wechat`
  - `walk_in`
  - `trial_session`
  - `other`
- `is_valid_contact` BOOLEAN NOT NULL
- `invalid_reason` ENUM NULL
  - `not_answered`
  - `rejected`
  - `hung_up`
  - `invalid_number`
  - `contact_later`
- `stage_at_followup` ENUM NOT NULL
  - 有效沟通保存后同步到 `customers.current_stage`，并写入 `customer_stage_logs`
  - 无效沟通保留客户原阶段
  - 成交、流失、暂缓由正式结果档案维护
- `surface_feedback` TEXT NOT NULL
- `primary_objection` ENUM NOT NULL
  - `price_high`
  - `studying_elsewhere`
  - `distance_far`
  - `schedule_conflict`
  - `need_consideration`
  - `child_unwilling`
  - `effect_uncertain`
  - `consultant_not_trusted`
  - `progress_mismatch_need_custom_class`
  - `demand_not_urgent`
  - `just_asking`
  - `insufficient_information`
- `secondary_objection` ENUM NULL
- `guessed_real_reason` TEXT NULL
- `willing_to_visit` BOOLEAN NULL
- `willing_to_trial` BOOLEAN NULL
- `decision_maker_role` VARCHAR(50) NULL
- `student_problem_summary` TEXT NULL
- `progress_match_status` VARCHAR(50) NULL
- `need_custom_class` BOOLEAN NULL
- `trust_in_professionalism` ENUM NULL
  - `high`
  - `medium`
  - `low`
- `communication_summary` TEXT NULL
- `next_action` VARCHAR(100) NOT NULL
- `next_followup_at` TIMESTAMP NOT NULL
- `result_status` ENUM NULL
  - `ongoing`
  - `won`
  - `lost`
  - `paused`
- `loss_reason` TEXT NULL
- `can_reactivate` BOOLEAN NULL
- `ai_adopted` BOOLEAN NULL
- `manual_notes` TEXT NULL
- `raw_input_text` TEXT NULL
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- `raw_input_text` 用于保存自然语言原始输入，便于后续自动结构化和复盘。
- 如果 `is_valid_contact = false`，则 AI 建议可以不生成。

### 4.5 `ai_suggestions` AI 建议表
用途：存储 AI 对某次跟进给出的结构化建议。

建议字段：
- `suggestion_id` UUID PK
- `followup_id` UUID NOT NULL FK -> customer_followups.followup_id
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `suggestion_type` ENUM NOT NULL
  - `followup_strategy`
  - `knowledge_recommendation`
  - `confidence_feedback`
- `model_provider` VARCHAR(50) NULL
- `model_name` VARCHAR(100) NULL
- `prompt_version` VARCHAR(50) NULL
- `conflict_warning` TEXT NULL
- `strategy_direction` TEXT NULL
- `recommended_script` TEXT NULL
- `confidence_feedback` TEXT NULL
- `knowledge_tip` TEXT NULL
- `raw_json` JSONB NOT NULL
- `latency_ms` INT NULL
- `token_input` INT NULL
- `token_output` INT NULL
- `status` ENUM NOT NULL
  - `success`
  - `fallback_rule`
  - `failed`
- `created_at` TIMESTAMP NOT NULL

关键说明：
- `raw_json` 用来保存标准结构化输出。
- 成本统计字段方便后续优化 Token 消耗。

### 4.5.1 `ai_suggestion_feedback` AI 建议反馈表
用途：记录咨询师是否准备采纳整份建议，独立于知识条目复制与采纳记录。

字段：
- `feedback_id` UUID PK
- `workspace_id` UUID NOT NULL FK -> workspaces.workspace_id
- `suggestion_id` UUID NOT NULL UNIQUE FK -> ai_suggestions.suggestion_id
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `recorded_by` UUID NOT NULL FK -> users.user_id
- `decision` ENUM NOT NULL
  - `adopted`
  - `not_applicable`
- `reason` TEXT NULL
- `source` VARCHAR(30) NOT NULL
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 原始 AI 建议保持不可变；反馈可以修正，但同一建议始终只计一条当前反馈。
- 主管可以查看团队统计，但不能替没有编辑权限的咨询师提交反馈。
- 工作空间、客户和操作人同时留存，避免跨机构统计串线。

### 4.5 `subject_knowledge_assets` 学科知识语料表
用途：存储可用于咨询场景的学科知识、年级难点、表达素材。

建议字段：
- `asset_id` UUID PK
- `subject` VARCHAR(50) NOT NULL
- `grade_band` VARCHAR(50) NOT NULL
- `topic_title` VARCHAR(200) NOT NULL
- `knowledge_type` ENUM NOT NULL
  - `learning_method`
  - `key_difficulty`
  - `progress_feature`
  - `common_misconception`
  - `trust_building_script`
  - `placement_advice`
- `applicable_scene` ENUM NOT NULL
  - `first_contact`
  - `invite_visit`
  - `after_trial`
  - `quote_close`
  - `lost_reactivation`
- `content_markdown` TEXT NOT NULL
- `summary` TEXT NULL
- `tags` JSONB NULL
- `school_context` VARCHAR(100) NULL
- `embedding` VECTOR(1536) NULL
- `is_active` BOOLEAN NOT NULL DEFAULT TRUE
- `created_by` UUID NULL FK -> users.user_id
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 这张表是后面做检索增强的基础。
- `content_markdown` 既方便后台录入，也方便前端展示。

### 4.5.1 `knowledge_items` 统一知识条目表（当前已实现）

用途：MVP 阶段统一维护可被咨询师后台查看、编辑，并可被 AI 攻单建议调用的知识条目。

已实现字段：
- `knowledge_id` UUID PK
- `item_type` ENUM NOT NULL
  - `sales`
  - `subject`
  - `student_psychology`
  - `inspiration_case`
- `title` VARCHAR(200) NOT NULL
- `category` VARCHAR(80) NOT NULL
- `scenario` VARCHAR(120) NULL
- `stage` VARCHAR(120) NULL
- `objection` VARCHAR(80) NULL
- `grade` VARCHAR(80) NULL
- `subject` VARCHAR(80) NULL
- `school_name` VARCHAR(120) NULL
- `topic` VARCHAR(120) NULL
- `parent_expression` TEXT NULL
- `real_reason` TEXT NULL
- `wrong_way` TEXT NULL
- `strategy` TEXT NULL
- `script` TEXT NULL
- `next_action` TEXT NULL
- `confidence_feedback` TEXT NULL
- `content` TEXT NULL
- `talking_points` TEXT NULL
- `diagnostic_questions` TEXT NULL
- `recommended_action` TEXT NULL
- `source_file` VARCHAR(200) NULL
- `tags` JSON NOT NULL
- `priority` VARCHAR(20) NOT NULL
- `is_active` BOOLEAN NOT NULL
- `is_deleted` BOOLEAN NOT NULL
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：
- 当前 AI 建议会根据年级、科目、学校、抗拒点和关键词匹配 `knowledge_items`。
- `is_deleted` 用于软删除，避免误删知识资产。
- `source_file` 用于追溯条目来自哪一批整理资料。

### 4.5.2 `knowledge_item_versions` 知识版本历史表（当前已实现）

用途：以只追加方式保存知识条目的业务快照，支持追溯修改来源和安全恢复误改内容。

已实现字段：
- `version_id` UUID PK
- `knowledge_id` UUID NOT NULL FK -> knowledge_items.knowledge_id
- `version_number` INTEGER NOT NULL
- `change_type` VARCHAR(40) NOT NULL
- `changed_by` UUID NOT NULL FK -> users.user_id
- `snapshot` JSON NOT NULL
- `change_notes` TEXT NULL
- `created_at` TIMESTAMP NOT NULL

约束与规则：
- `knowledge_id + version_number` 唯一，同一条知识按 1、2、3 递增。
- 新建、编辑、启停、审核、发布、归档、删除和恢复都会追加版本，不覆盖旧记录。
- 历史数据首次发生变更时先补一份 `baseline` 快照，避免升级前内容无法追溯。
- 恢复仅复制历史业务内容到当前条目；恢复后状态强制为 `pending_review`、`is_active=false`，审核人与发布时间清空。
- 恢复操作同时写入新版本和操作审计；重新审核发布前，咨询师和 AI 均不能使用该知识。

### 4.6 `followup_knowledge_links` 跟进与语料关联表
用途：记录某次跟进推荐了哪些语料，便于分析“什么语料更有用”。

建议字段：
- `link_id` UUID PK
- `followup_id` UUID NOT NULL FK -> customer_followups.followup_id
- `asset_id` UUID NOT NULL FK -> subject_knowledge_assets.asset_id
- `match_reason` TEXT NULL
- `is_clicked` BOOLEAN NOT NULL DEFAULT FALSE
- `is_used` BOOLEAN NOT NULL DEFAULT FALSE
- `created_at` TIMESTAMP NOT NULL

### 4.7 `customer_stage_logs` 客户阶段流转表
用途：记录客户从一个阶段流转到另一个阶段的历史。

建议字段：
- `log_id` UUID PK
- `customer_id` UUID NOT NULL FK -> customers.customer_id
- `from_stage` ENUM NULL
- `to_stage` ENUM NOT NULL
- `changed_by` UUID NOT NULL FK -> users.user_id
- `reason` TEXT NULL
- `created_at` TIMESTAMP NOT NULL

关键说明：
- 做过程复盘时，这张表很重要。
- 可以支持后续统计“某阶段卡了多久”。

### 4.8 `monthly_review_snapshots` 月度复盘快照表
用途：保存系统按周/月生成的诊断结果，便于管理层回看。

建议字段：
- `snapshot_id` UUID PK
- `period_type` ENUM NOT NULL
  - `weekly`
  - `monthly`
- `period_start` DATE NOT NULL
- `period_end` DATE NOT NULL
- `scope_type` ENUM NOT NULL
  - `global`
  - `campus`
  - `consultant`
- `scope_id` UUID NULL
- `summary_json` JSONB NOT NULL
- `generated_by` ENUM NOT NULL
  - `system`
  - `manual`
- `created_at` TIMESTAMP NOT NULL

关键说明：
- 第一版可以先用 JSONB 保存结果，避免过早拆太细。

### 4.9 `knowledge_usage_events` 知识使用事件表

用途：记录咨询师复制或采纳知识建议的行为，为后续分析知识条目与成交、流失结果的关系提供依据。

当前字段：

- `event_id` UUID PK
- `knowledge_id` UUID NOT NULL FK -> knowledge_items.knowledge_id
- `event_type` ENUM NOT NULL
  - `copied`
  - `adopted`
- `customer_id` UUID NULL FK -> customers.customer_id
- `followup_id` UUID NULL FK -> customer_followups.followup_id
- `suggestion_id` UUID NULL FK -> ai_suggestions.suggestion_id
- `recorded_by` UUID NOT NULL FK -> users.user_id
- `created_at` TIMESTAMP NOT NULL
- `updated_at` TIMESTAMP NOT NULL

关键说明：

- “复制”表示咨询师取用了内容，“采纳”表示咨询师明确认可本条建议。
- 后续可将事件与客户成交、流失结果关联，计算知识条目的实际转化贡献。

### 4.10 `notification_deliveries` 通知发送记录表

用途：保存飞书通知预览、真实发送、跳过和失败记录，支持运营检查、问题定位和防重复发送。

当前字段：

- `notification_id` UUID PK
- `scene` ENUM NOT NULL：逾期跟进、邀约前提醒、爽约挽回、主管日报
- `recipient_user_id` UUID NOT NULL FK -> users.user_id
- `recipient_open_id` VARCHAR NULL
- `title` VARCHAR NOT NULL
- `content` TEXT NOT NULL
- `status` ENUM NOT NULL：`preview`、`sent`、`failed`、`skipped`
- `source_type` VARCHAR NULL
- `source_id` VARCHAR NULL
- `dedupe_key` VARCHAR NOT NULL INDEX
- `sent_at` TIMESTAMP NULL
- `response_message_id` VARCHAR NULL
- `error_message` TEXT NULL
- `created_at`、`updated_at` TIMESTAMP NOT NULL

关键说明：

- 不保存 App Secret 或访问凭证。
- 真实发送前按 `dedupe_key` 查询已发送记录，避免同一业务提醒重复推送。
- 演示 `open_id`、未绑定账号和开放平台错误都必须保留可检查原因。

### 4.11 `operation_audit_logs` 关键操作审计表

用途：记录会影响账号、知识发布状态和客户最终结果的关键操作，便于管理员追溯。

当前字段：

- `audit_id` UUID PK
- `action` VARCHAR NOT NULL INDEX
- `entity_type` VARCHAR NOT NULL INDEX
- `entity_id` VARCHAR NULL INDEX
- `actor_id` UUID NULL FK -> users.user_id
- `summary` VARCHAR NOT NULL
- `details` JSON NOT NULL
- `created_at` TIMESTAMP NOT NULL INDEX

关键说明：

- 当前记录账号创建/修改/停用/密码重置/飞书绑定、知识审核/发布/批次撤回和客户结果登记。
- `details` 只保存变更字段、状态和数量等必要摘要，不保存密码、Token、飞书密钥或上传文件内容。

### 4.12 `system_error_logs` 系统错误记录表

用途：为未处理异常生成可查询错误编号，将用户反馈与具体请求对应起来。

当前字段：

- `error_id` UUID PK
- `request_id` VARCHAR NOT NULL INDEX
- `method` VARCHAR NOT NULL
- `path` VARCHAR NOT NULL
- `status_code` INTEGER NOT NULL
- `actor_id` UUID NULL FK -> users.user_id
- `error_type` VARCHAR NOT NULL
- `safe_message` VARCHAR NOT NULL
- `created_at` TIMESTAMP NOT NULL INDEX

关键说明：

- 用户页面只接收安全提示和 `error_id`，不返回异常原文。
- 表中不保存请求体、密码、Token、密钥或原始堆栈。

### 4.13 `customer_import_batches` 客户导入批次表

用途：记录一次 Excel/CSV 客户迁移的来源、负责人、汇总结果和撤回状态。

当前字段：

- `batch_id` UUID PK
- `source_type`、`source_name` VARCHAR NOT NULL
- `preview_token_digest` VARCHAR NOT NULL UNIQUE：只保存预览凭证摘要，用于防重复确认
- `status` ENUM NOT NULL：`completed`、`partially_reverted`、`reverted`
- `total_count`、`created_count`、`skipped_count`、`invalid_count` INTEGER NOT NULL
- `warning_count`、`reverted_count`、`retained_count` INTEGER NOT NULL
- `imported_by` UUID NOT NULL FK -> users.user_id
- `owner_id` UUID NOT NULL FK -> users.user_id
- `reverted_by` UUID NULL FK -> users.user_id
- `created_at`、`updated_at` TIMESTAMP NOT NULL

关键说明：

- 只保存安全文件名和统计，不保存上传文件内容。
- 咨询师导入时 `owner_id` 固定为本人；管理角色必须指定有效咨询师。

### 4.14 `customer_import_records` 客户导入逐行结果表

用途：记录每个 Excel/CSV 数据行的处理结果，并连接实际创建的客户。

当前字段：

- `record_id` UUID PK
- `batch_id` UUID NOT NULL FK -> customer_import_batches.batch_id
- `row_number` INTEGER NOT NULL
- `status` ENUM NOT NULL：`created`、`skipped`、`invalid`、`reverted`、`retained`
- `customer_id` UUID NULL FK -> customers.customer_id
- `reason` VARCHAR NOT NULL
- `warnings` JSON NOT NULL
- `created_at`、`updated_at` TIMESTAMP NOT NULL

关键说明：

- 不重复保存客户姓名、电话或 Excel 原始行，创建成功后只通过 `customer_id` 关联客户。

### 4.15 `customer_imported_followups` 客户导入历史跟进表

用途：保存用户明确勾选迁移的旧 Excel 横向跟进记录，与系统内正式跟进隔离。

- 关联导入批次、客户和所选负责咨询师。
- 保存源行、源列、原顺序、历史原文和可选发生日期。
- `inferred_day` 表示根据用户指定起始年份和月日推断；`unknown` 表示原记录未标日期或日期无效。
- 不参与客户阶段、今日任务、预约日历、超期提醒、数据质量有效跟进和 AI 攻单触发。
- 撤回采用客户软删除；存在跟进、邀约、任务、知识使用、阶段日志或结果时标记 `retained`。

## 5. 表关系说明

### 5.1 一对多关系
- 一个 `user` 可以拥有多个 `customers`
- 一个 `customer` 可以拥有多个 `customer_followups`
- 一个 `customer` 可以拥有多个 `customer_stage_logs`
- 一个 `customer_followup` 可以拥有多个 `ai_suggestions`
- 一个 `knowledge_item` 可以拥有多个 `knowledge_usage_events`
- 一个 `user` 可以拥有多个 `notification_deliveries`
- 一个 `user` 可以产生多个 `operation_audit_logs` 和 `system_error_logs`
- 一个 `customer_import_batch` 包含多个 `customer_import_records`
- 一个成功导入的 `customer_import_record` 最多关联一个 `customer`
- 一个 `customer_import_batch` 可以包含多个 `customer_imported_followups`
- 一个 `customer` 可以包含多个只读的 `customer_imported_followups`

### 5.2 多对多关系
- 一个 `customer_followup` 可以关联多个 `subject_knowledge_assets`
- 一个 `subject_knowledge_asset` 也可以被多次推荐
- 通过 `followup_knowledge_links` 做中间表

## 6. 关键字段规则建议

### 6.1 数据权限
- 所有涉及 `customers`、`customer_followups` 的查询都必须按 `owner_id` 或团队权限过滤。
- 咨询师默认只能看自己的客户。
- 主管可以看团队客户。

### 6.2 提交校验
- 无效沟通必须填写 `invalid_reason`
- 有效沟通必须填写 `communication_summary`
- 若客户状态为 `lost`，必须填写 `loss_reason`
- 若 `primary_objection = need_consideration`，建议补填 `guessed_real_reason`

### 6.3 AI 路由规则
- `is_valid_contact = false` 时不调用大模型
- 优先做规则判断，再决定是否做 AI 推理
- AI 输出必须落库，便于后续复盘和优化

## 7. 第一版可延后实现的表
以下内容可以先不做成正式表，等 MVP 跑通后再扩展：

- `objection_dictionary` 抗拒点字典表
- `schools` 学校字典表
- `campuses` 校区表
- `prompt_versions` 提示词版本表
- 非关键读取行为的全量访问日志

## 8. 推荐开发顺序

### 第一批
- `users`
- `customers`
- `customer_followups`

### 第二批
- `ai_suggestions`
- `customer_stage_logs`

### 第三批
- `subject_knowledge_assets`
- `followup_knowledge_links`
- `monthly_review_snapshots`

## 9. 当前结论
如果按这个结构开发，第一版已经足够支撑：

- 咨询师录入客户和跟进
- AI 输出策略建议
- 学科语料推荐
- 管理端看基础转化数据
- 周/月维度的流失原因诊断

下一步就可以继续把这些表翻译成 `API 接口清单`，再往下进入项目初始化和实际编码。

## 10. 2026-07-16 客户负责人转交记录

### 10.1 `customer_owner_transfers`

- `transfer_id`：转交记录主键
- `customer_id`：被转交客户
- `from_owner_id`：原负责人
- `to_owner_id`：新负责人
- `changed_by`：执行转交的管理账号
- `reason`：转交原因
- `transferred_at`：转交时间

### 10.2 数据连续性规则

- 客户、历史跟进、历史结果和导入历史不复制、不删除，原作者信息保持不变。
- 进行中的正式邀约和原负责人名下未完成的客户手工任务迁移给新负责人。
- 已结束邀约和原咨询师跟进作为历史事实只读保留。
- 咨询师的数据可见范围以客户当前 `owner_id` 为准，管理角色保留团队范围访问能力。

## 11. 2026-07-28 离职交接台账

### 11.1 `workspace_member_handoffs`

- `handoff_id`：交接批次主键。
- `workspace_id`：所属工作空间。
- `departed_membership_id`、`departed_user_id`：离职成员关系和账号。
- `receiving_manager_id`：接收资源池的直属主管。
- `triggered_by`：执行停用的管理账号。
- `status`、`reason`：交接状态和原因。
- `customer_count`、`pending_task_count`、`active_appointment_count`：整批迁移汇总。

### 11.2 `workspace_member_handoff_items`

- 每位交接客户一条记录，通过 `handoff_id` 归属批次。
- 保存原负责人、离职时接收主管、负责人转交记录和离职时客户阶段。
- 保存该客户迁移的未完成任务数和未来有效邀约数。
- 当前负责人和当前阶段不写回快照，查询时读取客户当前状态，便于追踪后续重新分配。

### 11.3 原子性

- 停用成员、生成批次、迁移客户、任务和邀约在同一数据库事务内完成。
- 任意客户迁移失败时，成员状态、已迁移客户和台账批次整批回滚。
- 已完成批次只追加保存，不因客户后来重新分配而改写。
