# 知识库整理工作台

这个目录用于把 `source-materials` 中的原始资料整理成可导入产品知识库的体系。

它不是最终数据库，而是中间层：

- 先判断资料属于哪个业务模块。
- 再去重、归并、抽象成咨询师可用的方法。
- 最后再导入产品内知识库表和 AI 推荐逻辑。

## 当前资料判断

第一批资料整体可以分成两大类：

1. 咨询师销售/转化资料：应进入主知识库，直接服务 AI 攻单建议。
2. 创意营销案例 100：应进入启发案例库，作为类比故事、思路启发、信心反馈素材，不应直接混入主销售 SOP。

## 建议阅读顺序

1. `source_inventory_v1.md`
2. `sales_conversion_system_v1.md`
3. `creative_marketing_cases_v1.md`
4. `dedupe_and_import_rules_v1.md`
5. `first_import_candidates_v1.md`
6. `subject_knowledge_sources_v1.md`
7. `readable_docx_report_v2.md`
8. `unreadable_materials_v1.md`
9. `school_info_strategy_v1.md`
10. `product_and_class_model_v1.md`
11. `material_gaps_v1.md`

## 与产品功能的关系

后续产品内知识库建议分成两个模块：

- `SalesKnowledgeItem`：销售转化知识条目。
- `InspirationCase`：营销/故事/案例启发条目。

AI 给咨询师建议时，应先返回主策略、关键话术、知识点提示，再按相似场景可选返回 1 个启发案例。
