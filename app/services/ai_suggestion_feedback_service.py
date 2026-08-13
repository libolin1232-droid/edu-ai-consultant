from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.workspace_context import WorkspaceActor
from app.models.ai_suggestion import AISuggestion, AISuggestionStatus
from app.models.ai_suggestion_feedback import (
    AISuggestionFeedback,
    AISuggestionFeedbackDecision,
)
from app.models.customer import Customer
from app.models.user import UserRole
from app.services.ai_usage_guard_service import USAGE_GUARD_REASONS


def save_ai_suggestion_feedback(
    db: Session,
    *,
    actor: WorkspaceActor,
    suggestion: AISuggestion,
    decision: AISuggestionFeedbackDecision,
    reason: str | None,
) -> AISuggestionFeedback:
    feedback = db.scalar(
        select(AISuggestionFeedback).where(
            AISuggestionFeedback.suggestion_id == suggestion.suggestion_id
        )
    )
    if feedback is None:
        feedback = AISuggestionFeedback(
            workspace_id=actor.workspace_id,
            suggestion_id=suggestion.suggestion_id,
            customer_id=suggestion.customer_id,
            recorded_by=actor.user_id,
            decision=decision,
            reason=reason,
        )
        db.add(feedback)
    else:
        feedback.recorded_by = actor.user_id
        feedback.decision = decision
        feedback.reason = reason
    db.commit()
    db.refresh(feedback)
    return feedback


def get_ai_suggestion_feedback(
    db: Session,
    suggestion_id: UUID,
) -> AISuggestionFeedback | None:
    return db.scalar(
        select(AISuggestionFeedback).where(
            AISuggestionFeedback.suggestion_id == suggestion_id
        )
    )


def get_ai_suggestion_performance(
    db: Session,
    *,
    actor: WorkspaceActor,
    days: int,
) -> dict:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(AISuggestion, AISuggestionFeedback)
        .join(Customer, Customer.customer_id == AISuggestion.customer_id)
        .outerjoin(
            AISuggestionFeedback,
            AISuggestionFeedback.suggestion_id == AISuggestion.suggestion_id,
        )
        .where(
            Customer.workspace_id == actor.workspace_id,
            Customer.is_deleted.is_(False),
            AISuggestion.created_at >= cutoff,
        )
    )
    if actor.role == UserRole.CONSULTANT:
        stmt = stmt.where(Customer.owner_id == actor.user_id)

    rows = db.execute(stmt).all()
    suggestions = [row[0] for row in rows]
    feedback_items = [row[1] for row in rows if row[1] is not None]
    adopted_count = sum(
        item.decision == AISuggestionFeedbackDecision.ADOPTED
        for item in feedback_items
    )
    not_applicable_count = sum(
        item.decision == AISuggestionFeedbackDecision.NOT_APPLICABLE
        for item in feedback_items
    )
    model_enhanced_count = sum(
        bool(item.raw_json.get("model_enhanced")) for item in suggestions
    )
    fallback_count = sum(
        item.model_provider is not None and item.status == AISuggestionStatus.FALLBACK_RULE
        for item in suggestions
    )
    usage_guard_count = sum(
        item.raw_json.get("model_fallback_reason") in USAGE_GUARD_REASONS
        for item in suggestions
    )
    latency_values = [
        item.latency_ms for item in suggestions if item.latency_ms is not None
    ]
    feedback_count = len(feedback_items)
    total = len(suggestions)
    return {
        "period_days": days,
        "scope": "personal" if actor.role == UserRole.CONSULTANT else "workspace",
        "suggestion_count": total,
        "customer_count": len({item.customer_id for item in suggestions}),
        "model_enhanced_count": model_enhanced_count,
        "fallback_count": fallback_count,
        "usage_guard_count": usage_guard_count,
        "rule_only_count": total - model_enhanced_count - fallback_count,
        "feedback_count": feedback_count,
        "feedback_coverage_rate": round(feedback_count / total, 4) if total else 0,
        "adopted_count": adopted_count,
        "not_applicable_count": not_applicable_count,
        "adoption_rate": round(adopted_count / feedback_count, 4) if feedback_count else 0,
        "average_latency_ms": (
            round(sum(latency_values) / len(latency_values)) if latency_values else None
        ),
        "token_input": sum(item.token_input or 0 for item in suggestions),
        "token_output": sum(item.token_output or 0 for item in suggestions),
    }
