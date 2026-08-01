from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.customer_import import CustomerImportBatch, CustomerImportRecord, CustomerImportedFollowup
from app.models.user import User, UserRole
from app.schemas.customer_import import (
    CustomerImportApplyResponse,
    CustomerImportAIMappingResponse,
    CustomerImportBatchResponse,
    CustomerImportedFollowupResponse,
    CustomerImportPrivacyPreviewResponse,
    CustomerImportPreviewResponse,
    CustomerImportRecordResponse,
    CustomerImportRevertResponse,
)
from app.services.ai_model_service import configured_model_gateway
from app.services.ai_usage_guard_service import evaluate_import_mapping_ai_usage_guard
from app.services.customer_import_ai_service import (
    analyze_customer_import_mapping,
    customer_import_ai_payload_digest,
)
from app.services.customer_import_service import (
    apply_customer_import,
    parse_column_mapping,
    parse_customer_import_file,
    preview_customer_import,
    revert_customer_import_batch,
)
from app.services.customer_import_privacy_service import build_customer_import_privacy_preview
from app.services.customer_import_template_service import build_customer_import_template
from app.services.customer_access_policy import CustomerAction, can_access_customer
from app.services.system_service import add_audit_log
from app.services.workspace_service import require_active_consultant_member

router = APIRouter()


@router.post("/import/privacy-preview", response_model=CustomerImportPrivacyPreviewResponse)
async def preview_customer_file_privacy_package(
    file: UploadFile = File(...),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerImportPrivacyPreviewResponse:
    try:
        table = parse_customer_import_file(file.filename or "customers.xlsx", await file.read())
        report = build_customer_import_privacy_preview(table)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return CustomerImportPrivacyPreviewResponse(**report)


@router.post("/import/ai-mapping", response_model=CustomerImportAIMappingResponse)
async def suggest_customer_import_mapping(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerImportAIMappingResponse:
    try:
        table = parse_customer_import_file(file.filename or "customers.xlsx", await file.read())
        privacy_report = build_customer_import_privacy_preview(table)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    gateway = configured_model_gateway()
    payload_digest = customer_import_ai_payload_digest(privacy_report["ai_payload"])
    guard = evaluate_import_mapping_ai_usage_guard(
        db,
        workspace_id=current_user.workspace_id,
        actor_id=current_user.user_id,
        payload_digest=payload_digest,
        gateway=gateway,
    )
    analysis = analyze_customer_import_mapping(
        privacy_report,
        gateway=gateway,
        timeout_seconds=settings.ai_import_mapping_timeout_seconds,
        blocked_reason=guard.reason if not guard.allowed else None,
    )
    if analysis.model_attempted:
        add_audit_log(
            db,
            action="customer.import.ai_mapping",
            entity_type="customer_import_privacy_package",
            actor_id=current_user.user_id,
            summary="使用脱敏分析包生成客户导入字段建议。",
            entity_id=analysis.payload_digest,
            details={
                "workspace_id": str(current_user.workspace_id),
                "payload_digest": analysis.payload_digest,
                "status": "success" if analysis.model_enhanced else "fallback",
                "provider": analysis.provider,
                "model_name": analysis.model_name,
                "prompt_version": analysis.prompt_version,
                "fallback_reason": analysis.fallback_reason,
                "table_structure": analysis.table_structure,
                "row_count": privacy_report["row_count"],
                "column_count": privacy_report["column_count"],
                "token_input": analysis.token_input,
                "token_output": analysis.token_output,
                "latency_ms": analysis.latency_ms,
            },
        )
        db.commit()

    return CustomerImportAIMappingResponse(
        model_attempted=analysis.model_attempted,
        model_enhanced=analysis.model_enhanced,
        model_provider=analysis.provider,
        model_name=analysis.model_name,
        fallback_reason=analysis.fallback_reason,
        table_structure=analysis.table_structure,
        structure_reason=analysis.structure_reason,
        detected_mapping=analysis.detected_mapping,
        suggestions=analysis.suggestions,
        warnings=analysis.warnings,
        latency_ms=analysis.latency_ms,
        token_input=analysis.token_input,
        token_output=analysis.token_output,
    )


def _resolve_import_owner(
    db: Session,
    current_user: WorkspaceActor,
    owner_id: UUID | None,
) -> User:
    if current_user.role == UserRole.CONSULTANT:
        return current_user.user
    if current_user.role == UserRole.PRINCIPAL or current_user.is_workspace_owner:
        if not owner_id or owner_id == current_user.user_id:
            return current_user.user
    if not owner_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="管理账号导入前请选择负责咨询师。",
        )
    try:
        owner, _ = require_active_consultant_member(
            db,
            workspace_id=current_user.workspace_id,
            user_id=owner_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return owner


def _accessible_import_batch(
    batch_id: UUID,
    db: Session,
    current_user: WorkspaceActor,
) -> CustomerImportBatch:
    batch = db.get(CustomerImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户导入批次不存在。")
    if current_user.role == UserRole.CONSULTANT and batch.imported_by != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看该导入批次。")
    return batch


@router.get("/import/template")
def download_customer_import_template(
    format: Literal["csv", "xlsx"] = Query(default="xlsx"),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> Response:
    file_name, media_type, content = build_customer_import_template(format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@router.post("/import/preview", response_model=CustomerImportPreviewResponse)
async def preview_customer_file(
    file: UploadFile = File(...),
    owner_id: UUID | None = Form(default=None),
    column_mapping: str | None = Form(default=None),
    import_history: bool = Form(default=False),
    history_start_year: int = Form(default=2025, ge=2000, le=2100),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerImportPreviewResponse:
    owner = _resolve_import_owner(db, current_user, owner_id)
    try:
        report = preview_customer_import(
            db=db,
            file_name=file.filename or "customers.xlsx",
            content=await file.read(),
            owner_id=owner.user_id,
            mapping_override=parse_column_mapping(column_mapping),
            import_history=import_history,
            history_start_year=history_start_year,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return CustomerImportPreviewResponse(**report)


@router.post("/import/apply", response_model=CustomerImportApplyResponse)
async def apply_customer_file(
    file: UploadFile = File(...),
    owner_id: UUID | None = Form(default=None),
    column_mapping: str | None = Form(default=None),
    preview_token: str = Form(...),
    import_history: bool = Form(default=False),
    history_start_year: int = Form(default=2025, ge=2000, le=2100),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerImportApplyResponse:
    owner = _resolve_import_owner(db, current_user, owner_id)
    try:
        report = apply_customer_import(
            db=db,
            file_name=file.filename or "customers.xlsx",
            content=await file.read(),
            owner_id=owner.user_id,
            imported_by=current_user.user_id,
            preview_token=preview_token,
            mapping_override=parse_column_mapping(column_mapping),
            import_history=import_history,
            history_start_year=history_start_year,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return CustomerImportApplyResponse(**report)


@router.get("/{customer_id}/imported-followups", response_model=list[CustomerImportedFollowupResponse])
def list_customer_imported_followups(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[CustomerImportedFollowupResponse]:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if not can_access_customer(current_user, customer, CustomerAction.VIEW):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    rows = db.execute(
        select(CustomerImportedFollowup, User.name)
        .outerjoin(User, User.user_id == CustomerImportedFollowup.consultant_id)
        .where(CustomerImportedFollowup.customer_id == customer_id)
        .order_by(
            CustomerImportedFollowup.occurred_at.desc(),
            CustomerImportedFollowup.sequence.desc(),
        )
    ).all()
    return [
        CustomerImportedFollowupResponse(
            **{
                field: getattr(item, field)
                for field in CustomerImportedFollowupResponse.model_fields
                if field != "consultant_name"
            },
            consultant_name=consultant_name,
        )
        for item, consultant_name in rows
    ]


@router.get("/import/batches", response_model=list[CustomerImportBatchResponse])
def list_customer_import_batches(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[CustomerImportBatchResponse]:
    importer = aliased(User)
    owner = aliased(User)
    stmt = (
        select(CustomerImportBatch, importer.name, owner.name)
        .outerjoin(importer, importer.user_id == CustomerImportBatch.imported_by)
        .outerjoin(owner, owner.user_id == CustomerImportBatch.owner_id)
    )
    if current_user.role == UserRole.CONSULTANT:
        stmt = stmt.where(CustomerImportBatch.imported_by == current_user.user_id)
    rows = db.execute(stmt.order_by(CustomerImportBatch.created_at.desc()).limit(limit)).all()
    return [
        CustomerImportBatchResponse(
            **{
                field: getattr(batch, field)
                for field in CustomerImportBatchResponse.model_fields
                if field not in {"importer_name", "owner_name"}
            },
            importer_name=importer_name,
            owner_name=owner_name,
        )
        for batch, importer_name, owner_name in rows
    ]


@router.get("/import/batches/{batch_id}/records", response_model=list[CustomerImportRecordResponse])
def list_customer_import_records(
    batch_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> list[CustomerImportRecordResponse]:
    _accessible_import_batch(batch_id, db, current_user)
    records = db.scalars(
        select(CustomerImportRecord)
        .where(CustomerImportRecord.batch_id == batch_id)
        .order_by(CustomerImportRecord.row_number.asc())
    ).all()
    return [CustomerImportRecordResponse.model_validate(record) for record in records]


@router.post("/import/batches/{batch_id}/revert", response_model=CustomerImportRevertResponse)
def revert_customer_import(
    batch_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> CustomerImportRevertResponse:
    batch = _accessible_import_batch(batch_id, db, current_user)
    return CustomerImportRevertResponse(
        **revert_customer_import_batch(db=db, batch=batch, reverted_by=current_user.user_id)
    )
