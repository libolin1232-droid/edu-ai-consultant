from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.ai_suggestion import AISuggestion, AISuggestionStatus, AISuggestionType
from app.models.followup import CustomerFollowup


def generate_followup_suggestion(db: Session, followup: CustomerFollowup) -> AISuggestion:
    if not followup.is_valid_contact:
        raw_json = {
            "conflict_warning": None,
            "strategy_direction": "无效沟通，建议按 SOP 明日复拨或改微信触达。",
            "recommended_script": None,
            "confidence_feedback": "这次属于无效触达，不必过度消耗精力，按节奏推进即可。",
            "knowledge_tip": None,
        }
        suggestion = AISuggestion(
            followup_id=followup.followup_id,
            customer_id=followup.customer_id,
            suggestion_type=AISuggestionType.FOLLOWUP_STRATEGY,
            raw_json=raw_json,
            strategy_direction=raw_json["strategy_direction"],
            confidence_feedback=raw_json["confidence_feedback"],
            status=AISuggestionStatus.FALLBACK_RULE,
            created_at=datetime.now(timezone.utc),
        )
    else:
        raw_json = {
            "conflict_warning": None,
            "strategy_direction": "先围绕家长核心顾虑建立专业信任，再推进到店或测评动作。",
            "recommended_script": "先认可家长的顾虑，再结合孩子当前阶段的学习特点给出具体判断。",
            "confidence_feedback": "你已经拿到了有效信息，下一步重点是把专业判断讲得更具体、更有信念感。",
            "knowledge_tip": "补充该年级该科目的关键重难点，帮助家长建立信任。",
        }
        suggestion = AISuggestion(
            followup_id=followup.followup_id,
            customer_id=followup.customer_id,
            suggestion_type=AISuggestionType.FOLLOWUP_STRATEGY,
            raw_json=raw_json,
            conflict_warning=raw_json["conflict_warning"],
            strategy_direction=raw_json["strategy_direction"],
            recommended_script=raw_json["recommended_script"],
            confidence_feedback=raw_json["confidence_feedback"],
            knowledge_tip=raw_json["knowledge_tip"],
            status=AISuggestionStatus.SUCCESS,
            created_at=datetime.now(timezone.utc),
        )

    db.add(suggestion)
    db.commit()
    db.refresh(suggestion)
    return suggestion
