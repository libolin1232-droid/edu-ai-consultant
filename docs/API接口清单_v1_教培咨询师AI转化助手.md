# 教培咨询师 AI 转化助手 API 接口清单 v1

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
- `POST /api/v1/followups/{followup_id}/ai-suggestions`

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
  "knowledge_tip": "可补充初二数学知识量和函数入门带来的变化。"
}
```

规则说明：
- 若 `is_valid_contact = false`，接口直接返回规则 SOP，不走大模型。

### 6.2 查看某次跟进的 AI 建议列表
- `GET /api/v1/followups/{followup_id}/ai-suggestions`

用途：
- 查看历史建议、重试结果和版本差异

## 7. 学科语料接口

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

### 8.1 管理首页概览
- `GET /api/v1/dashboard/overview`

用途：
- 返回总客户数、有效沟通率、邀约率、到访率等核心指标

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
