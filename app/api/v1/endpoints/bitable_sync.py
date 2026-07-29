from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_manager_or_admin
from app.core.workspace_context import WorkspaceActor
from app.schemas.bitable_sync import BitableProjectionPreview
from app.services.feishu_bitable_service import build_bitable_projection


router = APIRouter()


@router.get("/preview", response_model=BitableProjectionPreview)
def preview_bitable_projection(
    db: Session = Depends(get_db),
    current_actor: WorkspaceActor = Depends(require_manager_or_admin),
) -> BitableProjectionPreview:
    return build_bitable_projection(db, current_actor.user)
