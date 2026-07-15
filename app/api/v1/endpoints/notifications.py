from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_manager_or_admin
from app.models.notification import NotificationStatus
from app.models.user import User
from app.schemas.notification import (
    NotificationCandidateResponse,
    NotificationConfigResponse,
    NotificationDeliveryResponse,
    NotificationDispatchRequest,
    NotificationDispatchResponse,
    NotificationPreviewRequest,
)
from app.services.notification_service import (
    build_notification_candidates,
    candidate_to_dict,
    dispatch_notifications,
    list_notification_deliveries,
    notification_config_status,
)

router = APIRouter()


@router.get("/config", response_model=NotificationConfigResponse)
def get_notification_config(
    current_user: User = Depends(require_manager_or_admin),
) -> NotificationConfigResponse:
    return NotificationConfigResponse(**notification_config_status())


@router.post("/preview", response_model=list[NotificationCandidateResponse])
def preview_notifications(
    payload: NotificationPreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[NotificationCandidateResponse]:
    candidates = build_notification_candidates(db, current_user, payload.scenes)
    return [NotificationCandidateResponse(**candidate_to_dict(item)) for item in candidates]


@router.post("/dispatch", response_model=NotificationDispatchResponse)
def dispatch_notification_batch(
    payload: NotificationDispatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> NotificationDispatchResponse:
    candidates = build_notification_candidates(db, current_user, payload.scenes)
    try:
        deliveries = dispatch_notifications(
            db=db,
            candidates=candidates,
            confirm_live=payload.confirm_live,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    counts = {item: 0 for item in NotificationStatus}
    for delivery in deliveries:
        counts[delivery.status] += 1
    return NotificationDispatchResponse(
        mode="live" if payload.confirm_live else "preview",
        total=len(deliveries),
        sent=counts[NotificationStatus.SENT],
        previewed=counts[NotificationStatus.PREVIEW],
        skipped=counts[NotificationStatus.SKIPPED],
        failed=counts[NotificationStatus.FAILED],
        items=[NotificationDeliveryResponse.model_validate(item) for item in deliveries],
    )


@router.get("/deliveries", response_model=list[NotificationDeliveryResponse])
def get_notification_deliveries(
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[NotificationDeliveryResponse]:
    return [
        NotificationDeliveryResponse.model_validate(item)
        for item in list_notification_deliveries(db, limit=limit)
    ]
