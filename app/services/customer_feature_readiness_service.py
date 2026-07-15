from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.followup import CustomerFollowup


PLACEHOLDER_VALUES = {"", "待补充", "未填写", "未知"}


def _is_completed(value: str | None) -> bool:
    return (value or "").strip() not in PLACEHOLDER_VALUES


def analyze_customer_feature_readiness(db: Session, customer: Customer) -> dict[str, object]:
    missing_profile_fields: list[dict[str, str]] = []
    if not _is_completed(customer.student_grade):
        missing_profile_fields.append({"field": "student_grade", "label": "学生年级"})
    if not _is_completed(customer.intent_subject):
        missing_profile_fields.append({"field": "intent_subject", "label": "意向科目"})

    has_valid_followup = db.scalar(
        select(CustomerFollowup.followup_id)
        .where(
            CustomerFollowup.customer_id == customer.customer_id,
            CustomerFollowup.is_valid_contact.is_(True),
        )
        .limit(1)
    ) is not None
    knowledge_ready = not missing_profile_fields
    personalized_advice_ready = knowledge_ready and has_valid_followup
    if not knowledge_ready:
        message = "先补充学生年级和意向科目，完成后这里会匹配学科知识和参考话术。"
        next_action = "complete_profile"
    elif not has_valid_followup:
        message = "基础资料已完成。先完成首次有效沟通并保存家长反馈，之后会生成个性化攻单建议。"
        next_action = "record_valid_followup"
    else:
        message = "客户资料和有效跟进已具备，可以使用个性化建议。"
        next_action = "ready"
    return {
        "customer_id": customer.customer_id,
        "knowledge_ready": knowledge_ready,
        "personalized_advice_ready": personalized_advice_ready,
        "has_valid_followup": has_valid_followup,
        "missing_profile_fields": missing_profile_fields,
        "message": message,
        "next_action": next_action,
    }
