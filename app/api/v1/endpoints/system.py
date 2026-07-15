from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_admin
from app.models.system import OperationAuditLog, SystemErrorLog
from app.models.user import User
from app.schemas.system import OperationAuditLogResponse, SystemErrorLogResponse, SystemStatusResponse
from app.services.system_service import build_system_status

router = APIRouter()


@router.get("/status", response_model=SystemStatusResponse)
def get_system_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> SystemStatusResponse:
    return SystemStatusResponse(**build_system_status(db))


@router.get("/audit-logs", response_model=list[OperationAuditLogResponse])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=300),
    action: str | None = Query(default=None, max_length=80),
    entity_type: str | None = Query(default=None, max_length=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> list[OperationAuditLogResponse]:
    stmt = select(OperationAuditLog, User.name).outerjoin(User, User.user_id == OperationAuditLog.actor_id)
    if action:
        stmt = stmt.where(OperationAuditLog.action == action)
    if entity_type:
        stmt = stmt.where(OperationAuditLog.entity_type == entity_type)
    rows = db.execute(stmt.order_by(OperationAuditLog.created_at.desc()).limit(limit)).all()
    return [
        OperationAuditLogResponse(
            audit_id=audit.audit_id,
            action=audit.action,
            entity_type=audit.entity_type,
            entity_id=audit.entity_id,
            actor_id=audit.actor_id,
            actor_name=actor_name,
            summary=audit.summary,
            details=audit.details or {},
            created_at=audit.created_at,
        )
        for audit, actor_name in rows
    ]


@router.get("/errors", response_model=list[SystemErrorLogResponse])
def list_system_errors(
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
) -> list[SystemErrorLogResponse]:
    stmt = select(SystemErrorLog, User.name).outerjoin(User, User.user_id == SystemErrorLog.actor_id)
    rows = db.execute(stmt.order_by(SystemErrorLog.created_at.desc()).limit(limit)).all()
    return [
        SystemErrorLogResponse(
            error_id=error.error_id,
            request_id=error.request_id,
            method=error.method,
            path=error.path,
            status_code=error.status_code,
            actor_id=error.actor_id,
            actor_name=actor_name,
            error_type=error.error_type,
            safe_message=error.safe_message,
            created_at=error.created_at,
        )
        for error, actor_name in rows
    ]
