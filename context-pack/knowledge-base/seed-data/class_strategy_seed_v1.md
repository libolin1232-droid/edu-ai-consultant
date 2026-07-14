# 班型策略种子 v1

## 来源

- `product_and_class_model_v1.md`

## 01 标准小班

```text
title：标准小班适配策略
category：班型策略
scenario：测评后方案沟通/价格说明
stage：trial_wait_plan / quoted_wait_close
objection：price_high
parent_expression：小班是不是更划算？孩子能不能跟上？
real_reason：家长关注性价比，但也担心孩子进入班级后跟不上。
wrong_way：只强调小班便宜，忽略进度匹配和交付风险。
strategy：先确认孩子进度基本匹配，再解释小班的节奏、氛围和性价比。
script：如果孩子当前进度和班级节奏基本匹配，标准小班会比较适合，既有学习氛围，也能控制投入。但前提是孩子能跟得上，所以我们先看测评结果，确认断点不多再推荐小班。
next_action：先完成测评和断点确认，再判断是否进入标准小班。
confidence_feedback：敢先确认适配条件，会比直接推便宜班型更专业。
priority：P0
```

## 02 插班

```text
title：插班适配策略
category：班型策略
scenario：邀约前/测评后方案沟通
stage：contacted_wait_invite / trial_wait_plan
objection：progress_mismatch_need_custom_class
parent_expression：孩子能不能插班？现在跟不上怎么办？
real_reason：家长希望尽快进入学习，但担心进度差异导致听不懂。
wrong_way：为了尽快成交直接承诺可以插班。
strategy：先测出前置断点，再判断是否只需补少量内容后插班。
script：插班不是不能考虑，但不能直接硬插。我们要先看孩子和班级当前进度差多少，如果只是少量前置内容没补上，可以先短补再插班；如果断点比较多，就要换更稳妥的方案。
next_action：安排测评，确认断点数量和插班风险。
confidence_feedback：你把插班风险讲在前面，家长反而会觉得你负责。
priority：P0
```

## 03 短期补差

```text
title：短期补差适配策略
category：班型策略
scenario：考前补弱/章节断点处理
stage：trial_wait_plan / quoted_wait_close
objection：effect_uncertain
parent_expression：孩子就某一块不会，能不能短期补一下？
real_reason：家长希望快速解决明确短板，不想一上来投入长期方案。
wrong_way：不区分问题大小，直接推长期系统课程。
strategy：把短期补差定位为解决明确断点，不承诺替代长期能力建设。
script：如果孩子问题集中在某个章节或某类题型，短期补差是可以考虑的。它的目标是先把最影响分数的洞补上，但如果测评发现是长期基础和方法问题，就不能只靠几次短补解决。
next_action：用测评或错题分析判断是否属于明确短板。
confidence_feedback：把短补边界讲清楚，能减少后续期待落差。
priority：P1
```

## 04 定制组班

```text
title：定制组班适配策略
category：班型策略
scenario：进度不匹配/同水平学生组合
stage：trial_wait_plan
objection：progress_mismatch_need_custom_class
parent_expression：标准班不合适，有没有更匹配的班？
real_reason：家长希望既不要一对一太高投入，又担心普通班不适配。
wrong_way：只说可以组班，却不说明人数、时间和师资稳定性。
strategy：说明组班适合进度相近学生，必须确认人数、时间、师资和目标一致。
script：如果孩子和标准班进度不匹配，但能找到水平相近、目标相近的学生，定制组班会更稳。它不是随便拼班，而是要先确认孩子断点、上课时间、人数和老师安排。
next_action：收集同水平学生需求，评估组班可行性。
confidence_feedback：组班要讲清“定制”的条件，不要让家长以为马上一定能开。
priority：P0
```

## 05 一对一个性化

```text
title：一对一个性化适配策略
category：班型策略
scenario：基础断层/目标强/时间紧
stage：trial_wait_plan / quoted_wait_close
objection：price_high
parent_expression：一对一是不是太贵？有必要吗？
real_reason：家长担心投入高，但又怕普通班解决不了孩子问题。
wrong_way：只说一对一效果好，或用焦虑逼家长选择高价方案。
strategy：先判断孩子是否真的需要高投入个性化方案，再解释一对一的价值边界。
script：一对一不是所有孩子都必须选。只有当孩子基础断层明显、进度和班级差距大，或者目标很强时间又紧时，个性化方案才更有必要。我们先用测评判断孩子到底需不需要这么高投入的方式。
next_action：通过测评确认基础断层、目标时间和标准班适配度。
confidence_feedback：先替家长判断“有没有必要”，比直接推一对一更容易建立信任。
priority：P0
```
