import re
from collections import Counter
from typing import Any

from app.services.customer_import_service import ParsedCustomerTable, detect_column_mapping


FIELD_PROFILES = {
    "parent_name": ("家长称呼列", "person_name", "high", ["家长甲", "家长乙"]),
    "student_name": ("学生称呼列", "person_name", "high", ["学生甲", "学生乙"]),
    "phone": ("联系电话列", "phone", "high", ["138****0001", "139****0002"]),
    "student_grade": ("学生年级列", "grade", "medium", ["初一", "五年级"]),
    "intent_subject": ("意向科目列", "subject", "medium", ["数学", "英语"]),
    "lead_source": ("客户来源列", "lead_source", "medium", ["来源甲", "来源乙"]),
    "wechat_id": ("微信账号列", "account_id", "high", ["wx_****01", "wx_****02"]),
    "campus_name": ("目标校区列", "campus", "medium", ["某校区", "另一校区"]),
    "distance_km": ("到校距离列", "distance", "low", ["3.5公里", "10公里"]),
    "current_school": ("当前学校列", "school", "high", ["某小学", "某中学"]),
    "current_score_level": ("成绩层级列", "score_level", "medium", ["中等", "待提升"]),
    "current_learning_status": ("学习现状列", "learning_status", "high", ["[脱敏学习情况摘要]"]),
    "has_previous_tutoring": ("补课经历状态列", "boolean", "medium", ["是", "否"]),
    "is_learning_elsewhere": ("其他机构状态列", "boolean", "medium", ["是", "否"]),
}

BOOLEAN_VALUES = {"是", "否", "有", "无", "已添加", "未添加", "yes", "no", "true", "false", "1", "0"}


def _safe_unknown_profile(header: str) -> tuple[str, str, str, list[str]]:
    normalized = re.sub(r"\s+", "", header).lower()
    if re.search(r"家长|监护人|联系人|爸爸|妈妈", normalized) and re.search(
        r"姓名|名字|称呼|称谓|名", normalized
    ):
        return "家长称呼列", "person_name", "high", ["家长甲", "家长乙"]
    if re.search(r"学生|学员|孩子|娃娃|娃|宝贝", normalized) and re.search(
        r"姓名|名字|称呼|名", normalized
    ):
        return "学生称呼列", "person_name", "high", ["学生甲", "学生乙"]
    if re.search(r"手机|电话|联系方式|联系电话", normalized):
        return "联系电话列", "phone", "high", ["138****0001", "139****0002"]
    if re.search(r"年级|届别|学段", normalized):
        return "学生年级列", "grade", "medium", ["初一", "五年级"]
    if re.search(r"科目|学科|补习方向|辅导方向|咨询方向", normalized):
        return "意向科目列", "subject", "medium", ["数学", "英语"]
    if re.search(r"来源|渠道|获客|线索入口", normalized):
        return "客户来源列", "lead_source", "medium", ["来源甲", "来源乙"]
    if re.search(r"微信|wx", normalized) and not re.search(r"添加|状态|是否", normalized):
        return "微信账号列", "account_id", "high", ["wx_****01", "wx_****02"]
    if re.search(r"校区|到店门店|意向门店", normalized):
        return "目标校区列", "campus", "medium", ["某校区", "另一校区"]
    if re.search(r"距离|路程|公里|通勤", normalized):
        return "到校距离列", "distance", "low", ["3.5公里", "10公里"]
    if re.search(r"学校|就读院校|在读院校", normalized):
        return "当前学校列", "school", "high", ["某小学", "某中学"]
    if re.search(r"成绩|分数|排名|水平|基础", normalized):
        return "成绩层级列", "score_level", "medium", ["中等", "待提升"]
    if re.search(r"学情|学习现状|学习情况|问题描述|薄弱点", normalized):
        return "学习现状列", "learning_status", "high", ["[脱敏学习情况摘要]"]
    if re.search(r"补课|辅导经历|培训经历", normalized):
        return "补课经历状态列", "boolean", "medium", ["是", "否"]
    if re.search(r"在培|他机构|其他机构|外部机构", normalized):
        return "其他机构状态列", "boolean", "medium", ["是", "否"]
    if re.search(r"跟进|回访|沟通|备注|记录", normalized):
        return "历史跟进列", "followup_history", "high", ["[脱敏跟进摘要，含日期特征]"]
    if re.search(r"客户等级|客户级别|意向等级|线索等级", normalized):
        return "客户分层列", "customer_tier", "medium", ["等级甲", "等级乙"]
    if re.search(r"微信.*(添加|状态)|是否.*微信", normalized):
        return "微信状态列", "boolean", "medium", ["是", "否"]
    if normalized.startswith("未命名列"):
        return "未命名数据列", "unknown", "high", ["[不提供原始样例]"]
    return "自定义业务列", "unknown", "high", ["[不提供原始样例]"]


def _value_patterns(values: list[str]) -> dict[str, int]:
    patterns: Counter[str] = Counter()
    for value in values:
        compact = re.sub(r"[\s\-（）()]", "", value)
        lowered = value.strip().lower()
        if re.fullmatch(r"1\d{10}", compact):
            patterns["phone_like"] += 1
        elif re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            patterns["email_like"] += 1
        elif lowered in BOOLEAN_VALUES:
            patterns["boolean_like"] += 1
        elif re.fullmatch(r"[-+]?\d+(?:\.\d+)?", compact):
            patterns["number_like"] += 1
        elif re.search(r"(?:20\d{2}[-/.年])?\d{1,2}[-/.月]\d{1,2}(?:日|号)?", value):
            patterns["date_hint"] += 1
        elif len(value) >= 30:
            patterns["long_text"] += 1
        else:
            patterns["short_text"] += 1
    return dict(patterns)


def build_customer_import_privacy_preview(table: ParsedCustomerTable) -> dict[str, Any]:
    mapping = detect_column_mapping(table.headers)
    safe_columns: list[dict[str, Any]] = []
    local_columns: list[dict[str, Any]] = []
    for index, header in enumerate(table.headers, start=1):
        values = [str(row.get(header)).strip() for _, row in table.rows if row.get(header) not in (None, "")]
        field = mapping.get(header)
        safe_header, kind, sensitivity, synthetic_examples = (
            FIELD_PROFILES[field] if field else _safe_unknown_profile(header)
        )
        lengths = [len(value) for value in values]
        safe_profile = {
            "column_id": f"C{index}",
            "safe_header": safe_header,
            "inferred_kind": kind,
            "detected_field": field,
            "sensitivity": sensitivity,
            "non_empty_count": len(values),
            "unique_count": len(set(values)),
            "min_length": min(lengths, default=0),
            "max_length": max(lengths, default=0),
            "average_length": round(sum(lengths) / len(lengths), 1) if lengths else 0,
            "value_patterns": _value_patterns(values),
            "synthetic_examples": synthetic_examples,
        }
        safe_columns.append(safe_profile)
        local_columns.append(
            {
                "column_id": f"C{index}",
                "source_header": header,
                "safe_header": safe_header,
                "inferred_kind": kind,
                "sensitivity": sensitivity,
            }
        )

    ai_payload = {
        "profile_version": "customer-import-privacy-v1",
        "row_count": len(table.rows),
        "column_count": len(table.headers),
        "raw_values_included": False,
        "source_file_name_included": False,
        "columns": safe_columns,
    }
    return {
        "row_count": len(table.rows),
        "column_count": len(table.headers),
        "high_sensitivity_count": sum(column["sensitivity"] == "high" for column in safe_columns),
        "raw_values_included": False,
        "external_send_ready": True,
        "local_columns": local_columns,
        "ai_payload": ai_payload,
    }
