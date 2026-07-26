from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_manager_or_admin
from app.api.errors import workspace_invitation_http_error
from app.core.workspace_context import WorkspaceActor
from app.models.workspace import WorkspaceInvitation
from app.schemas.workspace import (
    PersonalWorkspaceCreate,
    WorkspaceCreateResponse,
    WorkspaceInvitationCreate,
    WorkspaceInvitationCreated,
    WorkspaceInvitationItem,
    WorkspaceOwnerTransferRequest,
    WorkspaceOwnerTransferResponse,
)
from app.services.workspace_invitation_service import (
    WorkspaceInvitationError,
    create_workspace_invitation,
    list_workspace_invitations,
    revoke_workspace_invitation,
)
from app.services.workspace_service import create_personal_workspace
from app.services.workspace_member_service import transfer_workspace_ownership

router = APIRouter()


def _invitation_item(invitation: WorkspaceInvitation) -> WorkspaceInvitationItem:
    return WorkspaceInvitationItem(
        invitation_id=invitation.invitation_id,
        workspace_id=invitation.workspace_id,
        mobile=invitation.mobile,
        role=invitation.role,
        supervisor_user_id=invitation.supervisor_user_id,
        status=invitation.status,
        invited_by=invitation.invited_by,
        accepted_by=invitation.accepted_by,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        created_at=invitation.created_at,
    )


@router.post(
    "/personal",
    response_model=WorkspaceCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_my_personal_workspace(
    payload: PersonalWorkspaceCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> WorkspaceCreateResponse:
    try:
        workspace, membership = create_personal_workspace(
            db,
            user=current_user.user,
            name=payload.name,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    db.commit()
    return WorkspaceCreateResponse(
        workspace_id=workspace.workspace_id,
        workspace_name=workspace.name,
        workspace_type=workspace.workspace_type,
        role=membership.role,
        is_owner=membership.is_owner,
    )


@router.get("/invitations", response_model=list[WorkspaceInvitationItem])
def list_invitations(
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> list[WorkspaceInvitationItem]:
    invitations = list_workspace_invitations(db, actor=current_user)
    db.commit()
    return [_invitation_item(invitation) for invitation in invitations]


@router.post(
    "/invitations",
    response_model=WorkspaceInvitationCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    payload: WorkspaceInvitationCreate,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> WorkspaceInvitationCreated:
    try:
        invitation, invite_token = create_workspace_invitation(
            db,
            actor=current_user,
            mobile=payload.mobile,
            role=payload.role,
            supervisor_user_id=payload.supervisor_user_id,
            expires_in_days=payload.expires_in_days,
        )
    except WorkspaceInvitationError as exc:
        raise workspace_invitation_http_error(exc) from exc
    db.commit()
    item = _invitation_item(invitation)
    return WorkspaceInvitationCreated(
        **item.model_dump(),
        invite_token=invite_token,
    )


@router.post(
    "/invitations/{invitation_id}/revoke",
    response_model=WorkspaceInvitationItem,
)
def revoke_invitation(
    invitation_id: UUID,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(require_manager_or_admin),
) -> WorkspaceInvitationItem:
    invitation = db.scalar(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.invitation_id == invitation_id
        )
    )
    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="邀请不存在。",
        )
    try:
        invitation = revoke_workspace_invitation(
            db,
            actor=current_user,
            invitation=invitation,
        )
    except WorkspaceInvitationError as exc:
        raise workspace_invitation_http_error(exc) from exc
    db.commit()
    return _invitation_item(invitation)


@router.post(
    "/owner-transfer",
    response_model=WorkspaceOwnerTransferResponse,
)
def transfer_owner(
    payload: WorkspaceOwnerTransferRequest,
    db: Session = Depends(get_db),
    current_user: WorkspaceActor = Depends(get_current_user),
) -> WorkspaceOwnerTransferResponse:
    try:
        previous_membership, new_membership, new_owner = (
            transfer_workspace_ownership(
                db,
                actor=current_user,
                new_owner_user_id=payload.new_owner_user_id,
                confirm_workspace_name=payload.confirm_workspace_name,
            )
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    db.commit()
    return WorkspaceOwnerTransferResponse(
        workspace_id=current_user.workspace_id,
        workspace_name=current_user.workspace_name,
        previous_owner_user_id=previous_membership.user_id,
        new_owner_user_id=new_membership.user_id,
        new_owner_name=new_owner.name,
        new_owner_role=new_membership.role,
    )
