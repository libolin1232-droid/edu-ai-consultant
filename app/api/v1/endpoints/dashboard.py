from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.core.workspace_context import WorkspaceActor
from app.models.user import UserRole
from app.schemas.data_quality import DataQualityReportResponse
from app.schemas.dashboard import (
    AppointmentRecoveryTrackingResponse,
    CapabilityIssueTrackingResponse,
    ConversionHistoryResponse,
    DashboardOverviewResponse,
    ManagerDashboardResponse,
)
from app.services.data_quality_service import analyze_data_quality
from app.services.dashboard_service import (
    get_capability_issue_tracking,
    get_appointment_recovery_tracking,
    get_conversion_history,
    get_dashboard_overview,
    get_manager_dashboard,
)
from app.services.workspace_service import require_active_consultant_member

router = APIRouter()


@router.get("/overview", response_model=DashboardOverviewResponse)
def dashboard_overview(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> DashboardOverviewResponse:
    return DashboardOverviewResponse(**get_dashboard_overview(db=db, current_user=current_user))


@router.get("/manager", response_model=ManagerDashboardResponse)
def manager_dashboard(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> ManagerDashboardResponse:
    return ManagerDashboardResponse(**get_manager_dashboard(db=db, current_user=current_user))


@router.get("/appointment-recovery", response_model=AppointmentRecoveryTrackingResponse)
def appointment_recovery_tracking(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> AppointmentRecoveryTrackingResponse:
    return AppointmentRecoveryTrackingResponse(**get_appointment_recovery_tracking(db=db))


@router.get("/capability-issues", response_model=CapabilityIssueTrackingResponse)
def capability_issue_tracking(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> CapabilityIssueTrackingResponse:
    return CapabilityIssueTrackingResponse(**get_capability_issue_tracking(db=db))


@router.get("/conversion-history", response_model=ConversionHistoryResponse)
def conversion_history(
    days: int = Query(default=30),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> ConversionHistoryResponse:
    if days not in {30, 90}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="仅支持近 30 天或近 90 天。")
    return ConversionHistoryResponse(**get_conversion_history(db=db, current_user=current_user, days=days))


@router.get("/data-quality", response_model=DataQualityReportResponse)
def data_quality_report(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
    consultant_id: UUID | None = Query(default=None),
    stale_days: int = Query(default=14, ge=7, le=90),
) -> DataQualityReportResponse:
    owner_id = current_user.user_id if current_user.role == UserRole.CONSULTANT else consultant_id
    if current_user.role == UserRole.CONSULTANT and consultant_id and consultant_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Consultant filter access denied.")
    if consultant_id and current_user.role != UserRole.CONSULTANT:
        try:
            require_active_consultant_member(
                db,
                workspace_id=current_user.workspace_id,
                user_id=consultant_id,
            )
        except ValueError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consultant not found.")
    return DataQualityReportResponse(
        **analyze_data_quality(db=db, owner_id=owner_id, stale_days=stale_days)
    )
