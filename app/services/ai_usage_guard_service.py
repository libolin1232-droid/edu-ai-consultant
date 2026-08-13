from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_suggestion import AISuggestion
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.system import OperationAuditLog
from app.services.ai_model_service import SuggestionModelGateway


USAGE_GUARD_REASONS = {
    "retry_cooldown",
    "daily_request_limit",
    "daily_token_limit",
}
IMPORT_MAPPING_AUDIT_ACTION = "customer.import.ai_mapping"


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


def _workspace_daily_usage(
    db: Session,
    *,
    workspace_id,
    current_time: datetime,
) -> tuple[int, int]:
    day_start = _china_day_start_utc(current_time)
    daily_suggestions = db.scalars(
        select(AISuggestion)
        .join(Customer, Customer.customer_id == AISuggestion.customer_id)
        .where(
            Customer.workspace_id == workspace_id,
            AISuggestion.model_provider.is_not(None),
            AISuggestion.created_at >= day_start,
        )
    ).all()
    actual_suggestion_calls = [
        item
        for item in daily_suggestions
        if item.raw_json.get("model_fallback_reason") not in USAGE_GUARD_REASONS
    ]
    import_audits = db.scalars(
        select(OperationAuditLog).where(
            OperationAuditLog.action == IMPORT_MAPPING_AUDIT_ACTION,
            OperationAuditLog.created_at >= day_start,
        )
    ).all()
    actual_import_calls = [
        item
        for item in import_audits
        if item.details.get("workspace_id") == str(workspace_id)
        and item.details.get("status") != "guarded"
    ]
    request_count = len(actual_suggestion_calls) + len(actual_import_calls)
    token_count = sum(
        (item.token_input or 0) + (item.token_output or 0)
        for item in actual_suggestion_calls
    ) + sum(
        int(item.details.get("token_input") or 0) + int(item.details.get("token_output") or 0)
        for item in actual_import_calls
    )
    return request_count, token_count


def _limit_result(request_count: int, token_count: int) -> AIUsageGuardResult:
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

    request_count, token_count = _workspace_daily_usage(
        db,
        workspace_id=customer.workspace_id,
        current_time=current_time,
    )
    return _limit_result(request_count, token_count)


def evaluate_import_mapping_ai_usage_guard(
    db: Session,
    *,
    workspace_id,
    actor_id,
    payload_digest: str,
    gateway: SuggestionModelGateway,
    now: datetime | None = None,
) -> AIUsageGuardResult:
    if not gateway.enabled:
        return AIUsageGuardResult(allowed=True)

    current_time = now or datetime.now(timezone.utc)
    cooldown_seconds = max(settings.ai_model_retry_cooldown_seconds, 0)
    if cooldown_seconds:
        latest = db.scalar(
            select(OperationAuditLog)
            .where(
                OperationAuditLog.action == IMPORT_MAPPING_AUDIT_ACTION,
                OperationAuditLog.actor_id == actor_id,
                OperationAuditLog.created_at
                >= current_time - timedelta(seconds=cooldown_seconds),
            )
            .order_by(OperationAuditLog.created_at.desc())
        )
        if (
            latest
            and latest.details.get("payload_digest") == payload_digest
            and latest.details.get("status") != "guarded"
        ):
            return AIUsageGuardResult(allowed=False, reason="retry_cooldown")

    request_count, token_count = _workspace_daily_usage(
        db,
        workspace_id=workspace_id,
        current_time=current_time,
    )
    return _limit_result(request_count, token_count)
