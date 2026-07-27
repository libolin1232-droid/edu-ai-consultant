from app.models.customer import Customer, CustomerStage


PROFILE_FIELD_META = {
    "student_name": ("学生姓名", "便于后续沟通和接待时准确称呼学生。"),
    "current_school": ("当前学校", "用于匹配学校进度、考试特点和知识资料。"),
    "current_score_level": ("成绩层级", "用于判断问题紧迫度和课程匹配方向。"),
    "current_learning_status": ("学习现状", "用于记录薄弱点、学习习惯和家长核心诉求。"),
    "target_course_type": ("目标课程类型", "用于避免话术擅自假设班课或一对一。"),
    "campus_name": ("目标校区", "用于安排到访、试听和接待资源。"),
    "distance_km": ("距离校区", "用于提前识别到访便利性和爽约风险。"),
}

CONTACTED_STAGES = {
    CustomerStage.CONTACTED_WAIT_INVITE,
    CustomerStage.CONTACTED_WAIT_TRIAL,
    CustomerStage.INVITED_WAIT_VISIT,
    CustomerStage.VISITED_WAIT_TRIAL,
    CustomerStage.TRIAL_WAIT_PLAN,
    CustomerStage.QUOTED_WAIT_CLOSE,
    CustomerStage.WON,
    CustomerStage.PAUSED,
    CustomerStage.LOST,
}

APPOINTMENT_STAGES = {
    CustomerStage.CONTACTED_WAIT_TRIAL,
    CustomerStage.INVITED_WAIT_VISIT,
    CustomerStage.VISITED_WAIT_TRIAL,
    CustomerStage.TRIAL_WAIT_PLAN,
    CustomerStage.QUOTED_WAIT_CLOSE,
    CustomerStage.WON,
    CustomerStage.PAUSED,
    CustomerStage.LOST,
}


def _has_value(value) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def analyze_customer_profile(customer: Customer) -> dict:
    required_fields = ["student_name"]
    if customer.current_stage in CONTACTED_STAGES:
        required_fields.extend(["current_school", "current_score_level", "current_learning_status", "target_course_type"])
    if customer.current_stage in APPOINTMENT_STAGES:
        required_fields.extend(["campus_name", "distance_km"])

    missing_fields = [
        {"field": field, "label": PROFILE_FIELD_META[field][0], "reason": PROFILE_FIELD_META[field][1]}
        for field in required_fields
        if not _has_value(getattr(customer, field))
    ]
    completed_count = len(required_fields) - len(missing_fields)
    completion_rate = round(completed_count / len(required_fields), 4) if required_fields else 1.0
    if not missing_fields:
        profile_status = "complete"
    elif len(missing_fields) >= max(2, len(required_fields) // 2):
        profile_status = "needs_attention"
    else:
        profile_status = "partial"
    return {
        "customer_id": customer.customer_id,
        "customer_stage": customer.current_stage,
        "required_count": len(required_fields),
        "completed_count": completed_count,
        "missing_count": len(missing_fields),
        "completion_rate": completion_rate,
        "profile_status": profile_status,
        "missing_fields": missing_fields,
    }
