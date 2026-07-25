from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.core.workspace_context import WorkspaceActor
from app.models.knowledge import (
    KnowledgeImportBatch,
    KnowledgeItem,
    KnowledgeItemType,
    KnowledgeReviewStatus,
)
from app.models.customer import Customer
from app.models.ai_suggestion import AISuggestion
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole
from app.schemas.knowledge import (
    KnowledgeItemCreate,
    KnowledgeItemResponse,
    KnowledgeItemUpdate,
    KnowledgeItemVersionResponse,
    KnowledgeImportApplyResponse,
    KnowledgeImportBatchResponse,
    KnowledgeImportPreviewResponse,
    KnowledgeBatchRevertResponse,
    KnowledgeGapResponse,
    KnowledgeRecommendationRequest,
    KnowledgeRecommendationResponse,
    KnowledgePublishRequest,
    KnowledgePublishResponse,
    KnowledgeReviewDecisionRequest,
    KnowledgeReviewQueueResponse,
    KnowledgeUsageEventCreate,
    KnowledgeUsageEventResponse,
    KnowledgeUsageSummaryResponse,
    KnowledgeEffectivenessResponse,
    ConsultantKnowledgePerformanceResponse,
    KnowledgeVersionRestoreRequest,
    KnowledgeVersionRestoreResponse,
)
from app.services.demo_data_guard import DemoDataDisabledError
from app.services.knowledge_import_service import apply_seed_import, preview_seed_import
from app.services.knowledge_file_import_service import apply_file_import, preview_file_import
from app.services.knowledge_import_template_service import build_import_template
from app.services.knowledge_review_service import (
    get_review_queue,
    list_import_batches,
    publish_items,
    revert_import_batch,
    review_item,
)
from app.services.knowledge_service import (
    create_knowledge_item,
    analyze_knowledge_gaps,
    list_knowledge_items,
    create_knowledge_usage_event,
    recommend_for_customer,
    soft_delete_knowledge_item,
    summarize_knowledge_usage,
    analyze_knowledge_effectiveness,
    analyze_consultant_knowledge_performance,
    update_knowledge_item,
)
from app.services.knowledge_version_service import (
    list_knowledge_versions,
    restore_knowledge_version,
)
from app.services.customer_feature_readiness_service import analyze_customer_feature_readiness
from app.services.customer_access_policy import CustomerAction, can_access_customer
from app.services.workspace_service import require_active_consultant_member

router = APIRouter()


def _resolve_consultant_filter(
    db: Session,
    current_user: WorkspaceActor,
    consultant_id: UUID | None,
) -> UUID | None:
    if current_user.role == UserRole.CONSULTANT:
        if consultant_id and consultant_id != current_user.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Consultant filter access denied.",
            )
        return current_user.user_id
    if consultant_id:
        try:
            require_active_consultant_member(
                db,
                workspace_id=current_user.workspace_id,
                user_id=consultant_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Consultant not found.",
            ) from exc
    return consultant_id


def _resolve_period(
    period: Literal["7d", "30d", "all", "custom"],
    start_date: date | None,
    end_date: date | None,
) -> tuple[datetime | None, datetime]:
    end_at = datetime.now(timezone.utc)
    start_at = None
    if period == "7d":
        start_at = end_at - timedelta(days=7)
    elif period == "30d":
        start_at = end_at - timedelta(days=30)
    elif period == "custom":
        if not start_date or not end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Custom period requires start_date and end_date.",
            )
        if start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_date must not be later than end_date.",
            )
        start_at = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        end_at = datetime.combine(end_date, time.max, tzinfo=timezone.utc)
    return start_at, end_at


@router.get("", response_model=list[KnowledgeItemResponse])
def list_knowledge(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
    item_type: KnowledgeItemType | None = Query(default=None),
    category: str | None = Query(default=None),
    grade: str | None = Query(default=None),
    subject: str | None = Query(default=None),
    objection: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    review_status: KnowledgeReviewStatus | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
) -> list[KnowledgeItemResponse]:
    if current_user.role == UserRole.CONSULTANT:
        is_active = True
        review_status = KnowledgeReviewStatus.PUBLISHED
    items = list_knowledge_items(
        db=db,
        item_type=item_type,
        category=category,
        grade=grade,
        subject=subject,
        objection=objection,
        keyword=keyword,
        is_active=is_active,
        review_status=review_status,
        limit=limit,
    )
    return [KnowledgeItemResponse.model_validate(item) for item in items]


@router.post("", response_model=KnowledgeItemResponse, status_code=status.HTTP_201_CREATED)
def create_knowledge(
    payload: KnowledgeItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeItemResponse:
    item = create_knowledge_item(
        db=db,
        payload=payload,
        created_by=current_user.user_id,
    )
    return KnowledgeItemResponse.model_validate(item)


@router.post("/recommendations", response_model=KnowledgeRecommendationResponse)
def recommend_knowledge(
    payload: KnowledgeRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> KnowledgeRecommendationResponse:
    if payload.customer_id:
        customer = db.get(Customer, payload.customer_id)
        if customer:
            readiness = analyze_customer_feature_readiness(db, customer)
            if not readiness["knowledge_ready"]:
                return KnowledgeRecommendationResponse(
                    items=[],
                    ready=False,
                    message=str(readiness["message"]),
                    missing_requirements=[item["label"] for item in readiness["missing_profile_fields"]],
                )
    items = recommend_for_customer(
        db=db,
        customer_id=payload.customer_id,
        followup_id=payload.followup_id,
        grade=payload.grade,
        subject=payload.subject,
        school_name=payload.school_name,
        objection=payload.objection,
        keyword=payload.keyword,
        limit=payload.limit,
    )
    return KnowledgeRecommendationResponse(items=[KnowledgeItemResponse.model_validate(item) for item in items])


@router.get("/gaps", response_model=KnowledgeGapResponse)
def get_knowledge_gaps(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeGapResponse:
    return KnowledgeGapResponse(**analyze_knowledge_gaps(db=db))


@router.get("/import/seed-preview", response_model=KnowledgeImportPreviewResponse)
def preview_seed_knowledge_import(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeImportPreviewResponse:
    try:
        report = preview_seed_import(db=db)
    except DemoDataDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return KnowledgeImportPreviewResponse(**report)


@router.get("/import/template")
def download_knowledge_import_template(
    format: Literal["md", "csv", "xlsx"] = Query(default="xlsx"),
    current_user: User = Depends(require_manager_or_admin),
) -> Response:
    file_name, media_type, content = build_import_template(format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )


@router.post("/import/seed-apply", response_model=KnowledgeImportApplyResponse)
def apply_seed_knowledge_import(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeImportApplyResponse:
    try:
        result = apply_seed_import(db=db, imported_by=current_user.user_id)
    except DemoDataDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return KnowledgeImportApplyResponse(**result)


@router.post("/import/file-preview", response_model=KnowledgeImportPreviewResponse)
async def preview_uploaded_knowledge_file(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeImportPreviewResponse:
    try:
        report = preview_file_import(db=db, file_name=file.filename or "knowledge.csv", content=await file.read())
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return KnowledgeImportPreviewResponse(**report)


@router.post("/import/file-apply", response_model=KnowledgeImportApplyResponse)
async def apply_uploaded_knowledge_file(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeImportApplyResponse:
    try:
        report = apply_file_import(
            db=db,
            file_name=file.filename or "knowledge.csv",
            content=await file.read(),
            imported_by=current_user.user_id,
        )
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return KnowledgeImportApplyResponse(**report)


@router.get("/review/queue", response_model=KnowledgeReviewQueueResponse)
def knowledge_review_queue(
    review_status: KnowledgeReviewStatus | None = Query(default=None),
    batch_id: UUID | None = Query(default=None),
    limit: int = Query(default=300, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeReviewQueueResponse:
    report = get_review_queue(db=db, review_status=review_status, batch_id=batch_id, limit=limit)
    return KnowledgeReviewQueueResponse(
        summary=report["summary"],
        items=[KnowledgeItemResponse.model_validate(item) for item in report["items"]],
    )


@router.post("/review/{knowledge_id}/decision", response_model=KnowledgeItemResponse)
def decide_knowledge_review(
    knowledge_id: UUID,
    payload: KnowledgeReviewDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeItemResponse:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    try:
        updated = review_item(
            db=db,
            item=item,
            decision=payload.decision,
            notes=payload.notes,
            reviewed_by=current_user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return KnowledgeItemResponse.model_validate(updated)


@router.post("/review/publish", response_model=KnowledgePublishResponse)
def publish_reviewed_knowledge(
    payload: KnowledgePublishRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgePublishResponse:
    if not payload.knowledge_ids and not payload.batch_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Select knowledge items or an import batch to publish.",
        )
    return KnowledgePublishResponse(
        **publish_items(
            db=db,
            published_by=current_user.user_id,
            knowledge_ids=payload.knowledge_ids,
            batch_id=payload.batch_id,
        )
    )


@router.get("/import/batches", response_model=list[KnowledgeImportBatchResponse])
def get_import_batches(
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[KnowledgeImportBatchResponse]:
    return [
        KnowledgeImportBatchResponse.model_validate(batch)
        for batch in list_import_batches(db=db, limit=limit)
    ]


@router.post("/import/batches/{batch_id}/revert", response_model=KnowledgeBatchRevertResponse)
def revert_knowledge_import_batch(
    batch_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeBatchRevertResponse:
    batch = db.get(KnowledgeImportBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import batch not found.")
    return KnowledgeBatchRevertResponse(
        **revert_import_batch(db=db, batch=batch, reverted_by=current_user.user_id)
    )


@router.get("/usage-summary", response_model=KnowledgeUsageSummaryResponse)
def get_knowledge_usage_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeUsageSummaryResponse:
    return KnowledgeUsageSummaryResponse(items=summarize_knowledge_usage(db=db))


@router.get("/effectiveness", response_model=KnowledgeEffectivenessResponse)
def get_knowledge_effectiveness(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
    period: Literal["7d", "30d", "all", "custom"] = Query(default="30d"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    consultant_id: UUID | None = Query(default=None),
    min_sample_size: int = Query(default=3, ge=1, le=100),
) -> KnowledgeEffectivenessResponse:
    recorded_by = _resolve_consultant_filter(db, current_user, consultant_id)
    start_at, end_at = _resolve_period(period, start_date, end_date)
    return KnowledgeEffectivenessResponse(
        **analyze_knowledge_effectiveness(
            db=db,
            recorded_by=recorded_by,
            start_at=start_at,
            end_at=end_at,
            period_key=period,
            min_sample_size=min_sample_size,
        )
    )


@router.get("/consultant-performance", response_model=ConsultantKnowledgePerformanceResponse)
def get_consultant_knowledge_performance(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
    period: Literal["7d", "30d", "all", "custom"] = Query(default="30d"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    consultant_id: UUID | None = Query(default=None),
    min_sample_size: int = Query(default=3, ge=1, le=100),
) -> ConsultantKnowledgePerformanceResponse:
    recorded_by = _resolve_consultant_filter(db, current_user, consultant_id)
    start_at, end_at = _resolve_period(period, start_date, end_date)
    return ConsultantKnowledgePerformanceResponse(
        **analyze_consultant_knowledge_performance(
            db=db,
            recorded_by=recorded_by,
            start_at=start_at,
            end_at=end_at,
            period_key=period,
            min_sample_size=min_sample_size,
        )
    )


@router.post("/{knowledge_id}/usage-events", response_model=KnowledgeUsageEventResponse, status_code=status.HTTP_201_CREATED)
def record_knowledge_usage(
    knowledge_id: UUID,
    payload: KnowledgeUsageEventCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> KnowledgeUsageEventResponse:
    item = db.get(KnowledgeItem, knowledge_id)
    if (
        not item
        or item.is_deleted
        or not item.is_active
        or item.review_status != KnowledgeReviewStatus.PUBLISHED
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active knowledge item not found.")
    customer = None
    if payload.customer_id:
        customer = db.get(Customer, payload.customer_id)
        if not customer or customer.is_deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
        if not can_access_customer(current_user, customer, CustomerAction.VIEW):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    if payload.followup_id:
        followup = db.get(CustomerFollowup, payload.followup_id)
        if not followup or (payload.customer_id and followup.customer_id != payload.customer_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Followup not found.")
        followup_customer = customer or db.get(Customer, followup.customer_id)
        if (
            not followup_customer
            or not can_access_customer(
                current_user,
                followup_customer,
                CustomerAction.VIEW,
            )
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Followup access denied.")
    if payload.suggestion_id:
        suggestion = db.get(AISuggestion, payload.suggestion_id)
        if not suggestion or (payload.customer_id and suggestion.customer_id != payload.customer_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI suggestion not found.")
    event = create_knowledge_usage_event(
        db=db,
        knowledge_id=knowledge_id,
        recorded_by=current_user.user_id,
        payload=payload,
    )
    return KnowledgeUsageEventResponse.model_validate(event)


@router.get("/{knowledge_id}", response_model=KnowledgeItemResponse)
def get_knowledge(
    knowledge_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> KnowledgeItemResponse:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    if current_user.role == UserRole.CONSULTANT and (
        not item.is_active or item.review_status != KnowledgeReviewStatus.PUBLISHED
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    return KnowledgeItemResponse.model_validate(item)


@router.get("/{knowledge_id}/versions", response_model=list[KnowledgeItemVersionResponse])
def get_knowledge_versions(
    knowledge_id: UUID,
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> list[KnowledgeItemVersionResponse]:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    return [
        KnowledgeItemVersionResponse.model_validate(version)
        for version in list_knowledge_versions(db, knowledge_id=knowledge_id, limit=limit)
    ]


@router.post(
    "/{knowledge_id}/versions/{version_number}/restore",
    response_model=KnowledgeVersionRestoreResponse,
)
def restore_knowledge_item_version(
    knowledge_id: UUID,
    version_number: int,
    payload: KnowledgeVersionRestoreRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeVersionRestoreResponse:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    try:
        restored_item, restored_version = restore_knowledge_version(
            db,
            item=item,
            version_number=version_number,
            restored_by=current_user.user_id,
            reason=payload.reason,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return KnowledgeVersionRestoreResponse(
        restored_from_version=version_number,
        new_version_number=restored_version.version_number,
        item=KnowledgeItemResponse.model_validate(restored_item),
    )


@router.patch("/{knowledge_id}", response_model=KnowledgeItemResponse)
def update_knowledge(
    knowledge_id: UUID,
    payload: KnowledgeItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> KnowledgeItemResponse:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    updated = update_knowledge_item(
        db=db,
        item=item,
        payload=payload,
        updated_by=current_user.user_id,
    )
    return KnowledgeItemResponse.model_validate(updated)


@router.delete("/{knowledge_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_knowledge(
    knowledge_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager_or_admin),
) -> None:
    item = db.get(KnowledgeItem, knowledge_id)
    if not item or item.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    soft_delete_knowledge_item(
        db=db,
        item=item,
        deleted_by=current_user.user_id,
    )
