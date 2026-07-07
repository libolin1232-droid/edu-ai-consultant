# 知识条目导入结构 v1

## SalesKnowledgeItem

用于销售转化、抗拒点处理、邀约、面谈、促单。

```text
title：条目标题
category：模块分类
scenario：适用场景
stage：客户阶段
objection：适用抗拒点
parent_expression：家长常见表达
real_reason：可能真实原因
wrong_way：错误应对
strategy：推荐策略
script：建议话术方向
next_action：下一步动作
confidence_feedback：给咨询师的信心反馈
source_file：来源资料
priority：优先级
```

## SubjectKnowledgeItem

用于学科知识、年级重难点、学习方法、专业信任建立。

```text
title：条目标题
category：学科知识/学习方法/年级特点
grade：适用年级
subject：适用科目
topic：知识主题
student_feature：学生特点
common_problem：常见问题
consultant_explanation：咨询师解释方式
diagnostic_questions：建议追问问题
talking_points：可直接引用要点
source_file：来源资料
priority：优先级
```

## StudentPsychologyItem

用于学生心理特点、家长沟通、孩子不愿意、厌学、注意力等问题。

```text
title：条目标题
grade_range：适用年级段
psychology_feature：心理特点
learning_behavior：常见学习行为
parent_expression：家长常见表达
consultant_explanation：咨询师解释方式
recommended_action：推荐动作
low_pressure_script：低压力沟通话术方向
source_file：来源资料
priority：优先级
```

## InspirationCase

用于 100 个创意营销案例，暂不进入主销售知识库。

```text
title：案例标题
theme：核心主题
business_principle：核心思想
matched_objection：可匹配抗拒点
consulting_scenario：适用咨询场景
story_summary：故事简述
consultant_takeaway：咨询师启发
do_not_misuse：不要误用
source_file：来源资料
priority：优先级
```
