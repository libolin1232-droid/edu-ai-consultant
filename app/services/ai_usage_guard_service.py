from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_suggestion import AISuggestion
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.services.ai_model_service import SuggestionModelGateway


USAGE_GUARD_REASONS = {
    "retry_cooldown",
    "daily_request_limit",
    "daily_token_limit",
}


@dataclass(frozen=True)
class AIUsageGuardResult:
    allowed: bool
    reason: str | None = None
    request_count: int = 0
    token_count: int = 0


def _china_day_start_utc(now: datetime) -> datetime:
    local_now = now.astimezone(ZoneInfo("Asia/Shanghai"))
    local_start = datetime.combine(local_now.date(), time.min, tzinfo=local_now.tzinfo)
    return local_start.astimezone(timezone.utc)


def evaluate_ai_usage_guard(
    db: Session,
    *,
    followup: CustomerFollowup,
    gateway: SuggestionModelGateway,
    now: datetime | None = None,
) -> AIUsageGuardResult:
    if not gateway.enabled:
        return AIUsageGuardResult(allowed=True)

    current_time = now or datetime.now(timezone.utc)
    cooldown_seconds = max(settings.ai_model_retry_cooldown_seconds, 0)
    if cooldown_seconds:
        latest = db.scalar(
            select(AISuggestion)
            .where(
                AISuggestion.followup_id == followup.followup_id,
                AISuggestion.model_provider.is_not(None),
                AISuggestion.created_at
                >= current_time - timedelta(seconds=cooldown_seconds),
            )
            .order_by(AISuggestion.created_at.desc())
        )
        if latest and latest.raw_json.get("model_fallback_reason") not in USAGE_GUARD_REASONS:
            return AIUsageGuardResult(allowed=False, reason="retry_cooldown")

    customer = db.get(Customer, followup.customer_id)
    if customer is None:
        return AIUsageGuardResult(allowed=True)

    daily_suggestions = db.scalars(
        select(AISuggestion)
        .join(Customer, Customer.customer_id == AISuggestion.customer_id)
        .where(
            Customer.workspace_id == customer.workspace_id,
            AISuggestion.model_provider.is_not(None),
            AISuggestion.created_at >= _china_day_start_utc(current_time),
        )
    ).all()
    actual_calls = [
        item
        for item in daily_suggestions
        if item.raw_json.get("model_fallback_reason") not in USAGE_GUARD_REASONS
    ]
    request_count = len(actual_calls)
    token_count = sum(
        (item.token_input or 0) + (item.token_output or 0)
        for item in actual_calls
    )
    if request_count >= settings.ai_model_daily_request_limit:
        return AIUsageGuardResult(
            allowed=False,
            reason="daily_request_limit",
            request_count=request_count,
            token_count=token_count,
        )
    if token_count >= settings.ai_model_daily_token_limit:
        return AIUsageGuardResult(
            allowed=False,
            reason="daily_token_limit",
            request_count=request_count,
            token_count=token_count,
        )
    return AIUsageGuardResult(
        allowed=True,
        request_count=request_count,
        token_count=token_count,
    )
