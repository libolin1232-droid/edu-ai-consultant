from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.manual_task import ManualTask
from app.models.task_resolution import CustomerTaskResolution
from app.models.user import User
from app.schemas.task import ManualTaskCreate, ManualTaskResponse, ManualTaskUpdate, TaskCenterResponse, TaskResolutionResponse, TaskResolveRequest
from app.services.task_service import build_task_center, create_manual_task, list_task_resolutions, resolve_task, update_manual_task

router = APIRouter()


@router.get("", response_model=TaskCenterResponse)
def get_task_center(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskCenterResponse:
    return build_task_center(db=db, current_user=current_user)


@router.get("/resolutions", response_model=list[TaskResolutionResponse])
def list_task_resolution_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[TaskResolutionResponse]:
    return list_task_resolutions(db=db, current_user=current_user, limit=limit)


@router.post("/manual", response_model=ManualTaskResponse)
def create_manual_task_endpoint(
    payload: ManualTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ManualTask:
    try:
        return create_manual_task(db=db, current_user=current_user, payload=payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.patch("/manual/{manual_task_id}", response_model=ManualTaskResponse)
def update_manual_task_endpoint(
    manual_task_id: UUID,
    payload: ManualTaskUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ManualTask:
    try:
        task = update_manual_task(db=db, current_user=current_user, task_id=manual_task_id, payload=payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Manual task not found.")
    return task


@router.post("/{task_id}/resolve", response_model=TaskResolutionResponse)
def resolve_task_endpoint(
    task_id: str,
    payload: TaskResolveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TaskResolutionResponse:
    try:
        resolution = resolve_task(db=db, current_user=current_user, task_id=task_id, payload=payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if not resolution:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    if isinstance(resolution, ManualTask):
        return TaskResolutionResponse(
            resolution_id=None,
            task_id=f"manual-{resolution.task_id}",
            task_type="manual_task",
            status=payload.status,
            notes=resolution.notes,
            resume_at=resolution.deferred_until,
            resolved_by=resolution.completed_by or current_user.user_id,
            customer_id=resolution.customer_id,
            created_at=resolution.updated_at or resolution.created_at,
        )
    assert isinstance(resolution, CustomerTaskResolution)
    return TaskResolutionResponse(
        resolution_id=resolution.resolution_id,
        task_id=resolution.task_id,
        task_type=resolution.task_type,
        status=resolution.status,
        notes=resolution.notes,
        resume_at=resolution.resume_at,
        resolved_by=resolution.resolved_by,
        customer_id=resolution.customer_id,
        created_at=resolution.updated_at or resolution.created_at,
    )
