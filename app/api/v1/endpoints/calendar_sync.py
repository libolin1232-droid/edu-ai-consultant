from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_manager_or_admin
from app.models.calendar_sync import FeishuCalendarSyncStatus
from app.models.user import User
from app.schemas.calendar_sync import (
    AppointmentCalendarSyncResponse,
    CalendarSyncConfigResponse,
    CalendarSyncRunRequest,
    CalendarSyncRunResponse,
)
from app.services.feishu_calendar_service import (
    calendar_sync_config_status,
    enqueue_missing_appointment_syncs,
    list_calendar_syncs,
    process_calendar_syncs,
)

router = APIRouter()


@router.get("/config", response_model=CalendarSyncConfigResponse)
def get_calendar_sync_config(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> CalendarSyncConfigResponse:
    return CalendarSyncConfigResponse(**calendar_sync_config_status(db))


@router.post("/run", response_model=CalendarSyncRunResponse)
def run_calendar_sync(
    payload: CalendarSyncRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> CalendarSyncRunResponse:
    newly_queued = enqueue_missing_appointment_syncs(db)
    try:
        syncs = process_calendar_syncs(
            db,
            confirm_live=payload.confirm_live,
            include_failed=payload.include_failed,
            limit=payload.limit,
            appointment_ids=payload.appointment_ids,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    counts = {sync_status: 0 for sync_status in FeishuCalendarSyncStatus}
    for sync in syncs:
        counts[sync.status] += 1
    return CalendarSyncRunResponse(
        mode="live" if payload.confirm_live else "preview",
        newly_queued=newly_queued,
        total=len(syncs),
        pending=counts[FeishuCalendarSyncStatus.PENDING],
        synced=counts[FeishuCalendarSyncStatus.SYNCED],
        failed=counts[FeishuCalendarSyncStatus.FAILED],
        items=[
            AppointmentCalendarSyncResponse.model_validate(sync)
            for sync in syncs
        ],
    )


@router.get("/records", response_model=list[AppointmentCalendarSyncResponse])
def get_calendar_sync_records(
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[AppointmentCalendarSyncResponse]:
    return [
        AppointmentCalendarSyncResponse.model_validate(sync)
        for sync in list_calendar_syncs(db, limit=limit)
    ]
