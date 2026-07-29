from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_manager_or_admin
from app.core.workspace_context import WorkspaceActor
from app.models.bitable_sync import FeishuBitableBinding
from app.schemas.bitable_sync import (
    BitableBindingResponse,
    BitableConfigResponse,
    BitableProjectionPreview,
    BitableRefreshRequest,
    BitableSetupRequest,
    BitableSyncResponse,
)
from app.services.feishu_bitable_client import FeishuBitableClient, FeishuBitableError
from app.services.feishu_bitable_service import (
    bitable_config_status,
    build_bitable_projection,
    build_synthetic_bitable_projection,
    refresh_bitable_projection,
    setup_bitable_binding,
)


router = APIRouter()


def _binding_response(
    binding: FeishuBitableBinding,
    app_url: str | None = None,
) -> BitableBindingResponse:
    return BitableBindingResponse(
        binding_id=binding.binding_id,
        status=binding.status.value,
        app_url=app_url
        or FeishuBitableClient.app_url(
            binding.app_token,
            binding.customer_table_id,
        ),
        customer_table_id=binding.customer_table_id,
        appointment_table_id=binding.appointment_table_id,
        task_table_id=binding.task_table_id,
        last_synced_at=binding.last_synced_at,
        error_message=binding.error_message,
    )


@router.get("/preview", response_model=BitableProjectionPreview)
def preview_bitable_projection(
    db: Session = Depends(get_db),
    current_actor: WorkspaceActor = Depends(require_manager_or_admin),
) -> BitableProjectionPreview:
    return build_bitable_projection(db, current_actor.user)


@router.get("/config", response_model=BitableConfigResponse)
def get_bitable_config(
    db: Session = Depends(get_db),
    current_actor: WorkspaceActor = Depends(require_manager_or_admin),
) -> BitableConfigResponse:
    config = bitable_config_status(db)
    binding = config.pop("binding")
    app_url = config.pop("app_url")
    return BitableConfigResponse(
        **config,
        binding=_binding_response(binding, app_url) if binding else None,
    )


@router.post("/setup", response_model=BitableBindingResponse)
def setup_bitable(
    payload: BitableSetupRequest,
    db: Session = Depends(get_db),
    current_actor: WorkspaceActor = Depends(require_manager_or_admin),
) -> BitableBindingResponse:
    template = build_bitable_projection(db, current_actor.user)
    try:
        binding = setup_bitable_binding(
            db,
            current_actor.user,
            template,
            confirm_live=payload.confirm_live,
            existing_app_token=payload.existing_app_token,
            share_with_current_user=payload.share_with_current_user,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except FeishuBitableError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"飞书多维表格初始化失败：{exc}",
        ) from exc
    return _binding_response(binding)


@router.post("/refresh", response_model=BitableSyncResponse)
def refresh_bitable(
    payload: BitableRefreshRequest,
    db: Session = Depends(get_db),
    current_actor: WorkspaceActor = Depends(require_manager_or_admin),
) -> BitableSyncResponse:
    projection = build_bitable_projection(db, current_actor.user)
    if payload.data_mode == "workspace_projection":
        if not payload.confirm_masked_projection:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="同步工作空间脱敏投影需要显式确认 confirm_masked_projection=true。",
            )
    else:
        projection = build_synthetic_bitable_projection(projection)
    try:
        binding, table_results = refresh_bitable_projection(
            db,
            current_actor.user,
            projection,
            confirm_live=payload.confirm_live,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except FeishuBitableError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"飞书多维表格刷新失败：{exc}",
        ) from exc
    return BitableSyncResponse(
        mode="live",
        data_mode=payload.data_mode,
        source_of_truth=projection.source_of_truth,
        writeback_enabled=projection.writeback_enabled,
        app_url=FeishuBitableClient.app_url(
            binding.app_token,
            binding.customer_table_id,
        ),
        tables=table_results,
    )
