import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.core.workspace_context import WorkspaceActor
from app.db.workspace_scope import set_session_workspace
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    InvitationStatus,
    MembershipStatus,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceStatus,
    WorkspaceType,
)
from app.services.system_service import add_audit_log
from app.services.workspace_member_service import manageable_member_roles
from app.services.workspace_service import add_workspace_member, get_active_membership


class WorkspaceInvitationError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _mask_mobile(mobile: str) -> str:
    if len(mobile) <= 4:
        return "*" * len(mobile)
    return f"{mobile[:3]}****{mobile[-4:]}"


def _load_pending_invitation(
    db: Session,
    *,
    invite_token: str,
) -> WorkspaceInvitation:
    invitation = db.scalar(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.token_hash == _hash_invite_token(invite_token)
        )
    )
    if not invitation:
        raise WorkspaceInvitationError("not_found", "邀请不存在或邀请码无效。")
    if invitation.status != InvitationStatus.PENDING:
        raise WorkspaceInvitationError(
            "not_pending",
            "该邀请已被接受、撤销或失效。",
        )
    if _as_utc(invitation.expires_at) <= _utc_now():
        raise WorkspaceInvitationError("expired", "该邀请已经过期，请联系机构重新邀请。")
    return invitation


def _require_invitation_supervisor(
    db: Session,
    *,
    actor: WorkspaceActor,
    role: UserRole,
    supervisor_user_id,
):
    if role != UserRole.CONSULTANT:
        if supervisor_user_id is not None:
            raise WorkspaceInvitationError(
                "invalid_supervisor",
                "只有咨询师需要设置直属主管。",
            )
        return None

    if actor.role == UserRole.CONSULTANT_MANAGER and not actor.is_workspace_owner:
        if supervisor_user_id not in {None, actor.user_id}:
            raise WorkspaceInvitationError(
                "forbidden_supervisor",
                "主管只能邀请加入自己的咨询师。",
            )
        supervisor_user_id = actor.user_id
    if supervisor_user_id is None:
        raise WorkspaceInvitationError(
            "supervisor_required",
            "邀请咨询师时必须设置直属主管。",
        )

    _validate_supervisor_membership(
        db,
        workspace_id=actor.workspace_id,
        supervisor_user_id=supervisor_user_id,
    )
    return supervisor_user_id


def _validate_supervisor_membership(
    db: Session,
    *,
    workspace_id,
    supervisor_user_id,
) -> None:
    supervisor = db.get(User, supervisor_user_id)
    membership = get_active_membership(
        db,
        workspace_id=workspace_id,
        user_id=supervisor_user_id,
    )
    if (
        not supervisor
        or supervisor.status != UserStatus.ACTIVE
        or not membership
        or membership.role != UserRole.CONSULTANT_MANAGER
    ):
        raise WorkspaceInvitationError(
            "invalid_supervisor",
            "直属主管必须是当前团队内启用中的主管。",
        )


def create_workspace_invitation(
    db: Session,
    *,
    actor: WorkspaceActor,
    mobile: str,
    role: UserRole,
    supervisor_user_id,
    expires_in_days: int,
) -> tuple[WorkspaceInvitation, str]:
    if actor.workspace_type != WorkspaceType.TEAM:
        raise WorkspaceInvitationError(
            "team_required",
            "个人空间不能邀请团队成员。",
        )
    if role not in manageable_member_roles(actor):
        raise WorkspaceInvitationError(
            "forbidden_role",
            "当前账号无权邀请该角色。",
        )
    mobile = mobile.strip()
    if mobile == actor.mobile:
        raise WorkspaceInvitationError(
            "self_invitation",
            "不能邀请当前登录账号自己。",
        )

    supervisor_user_id = _require_invitation_supervisor(
        db,
        actor=actor,
        role=role,
        supervisor_user_id=supervisor_user_id,
    )
    existing_user = db.scalar(select(User).where(User.mobile == mobile))
    if existing_user and existing_user.status != UserStatus.ACTIVE:
        raise WorkspaceInvitationError(
            "inactive_user",
            "该手机号对应账号已被全局停用，请先由系统管理员处理。",
        )
    if existing_user and get_active_membership(
        db,
        workspace_id=actor.workspace_id,
        user_id=existing_user.user_id,
    ):
        raise WorkspaceInvitationError(
            "already_member",
            "该账号已经是当前团队成员。",
        )

    now = _utc_now()
    pending = db.scalars(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.mobile == mobile,
            WorkspaceInvitation.status == InvitationStatus.PENDING,
        )
    ).all()
    for invitation in pending:
        if _as_utc(invitation.expires_at) > now:
            raise WorkspaceInvitationError(
                "pending_exists",
                "该手机号已有待接受邀请，请撤销后再重新邀请。",
            )
        invitation.status = InvitationStatus.EXPIRED
        db.add(invitation)

    invite_token = secrets.token_urlsafe(32)
    invitation = WorkspaceInvitation(
        workspace_id=actor.workspace_id,
        mobile=mobile,
        role=role,
        supervisor_user_id=supervisor_user_id,
        token_hash=_hash_invite_token(invite_token),
        status=InvitationStatus.PENDING,
        invited_by=actor.user_id,
        expires_at=now + timedelta(days=expires_in_days),
    )
    db.add(invitation)
    db.flush()
    add_audit_log(
        db,
        action="workspace.invitation_create",
        entity_type="workspace_invitation",
        entity_id=invitation.invitation_id,
        actor_id=actor.user_id,
        summary="创建团队成员邀请",
        details={
            "workspace_id": str(actor.workspace_id),
            "mobile": _mask_mobile(mobile),
            "role": role.value,
            "supervisor_user_id": (
                str(supervisor_user_id) if supervisor_user_id else None
            ),
            "expires_at": invitation.expires_at.isoformat(),
        },
    )
    return invitation, invite_token


def list_workspace_invitations(
    db: Session,
    *,
    actor: WorkspaceActor,
) -> list[WorkspaceInvitation]:
    if actor.workspace_type != WorkspaceType.TEAM:
        return []
    stmt = select(WorkspaceInvitation)
    if actor.role == UserRole.CONSULTANT_MANAGER and not actor.is_workspace_owner:
        stmt = stmt.where(WorkspaceInvitation.invited_by == actor.user_id)
    invitations = list(
        db.scalars(
            stmt.order_by(WorkspaceInvitation.created_at.desc())
        ).all()
    )
    now = _utc_now()
    for invitation in invitations:
        if (
            invitation.status == InvitationStatus.PENDING
            and _as_utc(invitation.expires_at) <= now
        ):
            invitation.status = InvitationStatus.EXPIRED
            db.add(invitation)
    db.flush()
    return invitations


def revoke_workspace_invitation(
    db: Session,
    *,
    actor: WorkspaceActor,
    invitation: WorkspaceInvitation,
) -> WorkspaceInvitation:
    if invitation.workspace_id != actor.workspace_id:
        raise WorkspaceInvitationError(
            "not_found",
            "邀请不存在。",
        )
    if (
        actor.role == UserRole.CONSULTANT_MANAGER
        and not actor.is_workspace_owner
        and invitation.invited_by != actor.user_id
    ):
        raise WorkspaceInvitationError(
            "forbidden_role",
            "主管只能撤销自己创建的邀请。",
        )
    if invitation.status != InvitationStatus.PENDING:
        raise WorkspaceInvitationError(
            "not_pending",
            "只有待接受邀请可以撤销。",
        )
    invitation.status = InvitationStatus.REVOKED
    db.add(invitation)
    add_audit_log(
        db,
        action="workspace.invitation_revoke",
        entity_type="workspace_invitation",
        entity_id=invitation.invitation_id,
        actor_id=actor.user_id,
        summary="撤销团队成员邀请",
        details={
            "workspace_id": str(actor.workspace_id),
            "mobile": _mask_mobile(invitation.mobile),
            "role": invitation.role.value,
        },
    )
    return invitation


def preview_workspace_invitation(
    db: Session,
    *,
    invite_token: str,
) -> dict:
    invitation = _load_pending_invitation(db, invite_token=invite_token)
    workspace = db.get(Workspace, invitation.workspace_id)
    if (
        not workspace
        or workspace.status != WorkspaceStatus.ACTIVE
        or workspace.workspace_type != WorkspaceType.TEAM
    ):
        raise WorkspaceInvitationError("workspace_unavailable", "邀请对应的团队不可用。")
    existing_user = db.scalar(select(User.user_id).where(User.mobile == invitation.mobile))
    return {
        "workspace_name": workspace.name,
        "masked_mobile": _mask_mobile(invitation.mobile),
        "role": invitation.role,
        "expires_at": invitation.expires_at,
        "existing_account": existing_user is not None,
    }


def accept_workspace_invitation(
    db: Session,
    *,
    invite_token: str,
    password: str,
    name: str | None,
) -> tuple[User, WorkspaceMembership, Workspace, WorkspaceInvitation]:
    invitation = _load_pending_invitation(db, invite_token=invite_token)

    workspace = db.get(Workspace, invitation.workspace_id)
    if (
        not workspace
        or workspace.status != WorkspaceStatus.ACTIVE
        or workspace.workspace_type != WorkspaceType.TEAM
    ):
        raise WorkspaceInvitationError("workspace_unavailable", "邀请对应的团队不可用。")
    set_session_workspace(db, invitation.workspace_id)

    user = db.scalar(select(User).where(User.mobile == invitation.mobile))
    if user:
        if user.status != UserStatus.ACTIVE:
            raise WorkspaceInvitationError("inactive_user", "当前账号已停用。")
        if not user.password_hash or not verify_password(password, user.password_hash):
            raise WorkspaceInvitationError(
                "invalid_credentials",
                "该手机号已有账号，请输入原账号密码。",
            )
    else:
        if not name:
            raise WorkspaceInvitationError(
                "name_required",
                "首次加入系统时需要填写姓名。",
            )
        user = User(
            name=name.strip(),
            mobile=invitation.mobile,
            role=invitation.role,
            status=UserStatus.ACTIVE,
            password_hash=hash_password(password),
        )
        db.add(user)
        db.flush()

    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == invitation.workspace_id,
            WorkspaceMembership.user_id == user.user_id,
        )
    )
    if membership and membership.status == MembershipStatus.ACTIVE:
        raise WorkspaceInvitationError("already_member", "当前账号已经加入该团队。")

    supervisor_user_id = invitation.supervisor_user_id
    if invitation.role == UserRole.CONSULTANT:
        if supervisor_user_id is None:
            raise WorkspaceInvitationError(
                "supervisor_required",
                "该邀请缺少直属主管，请联系机构重新邀请。",
            )
        _validate_supervisor_membership(
            db,
            workspace_id=invitation.workspace_id,
            supervisor_user_id=supervisor_user_id,
        )
    if membership:
        membership.role = invitation.role
        membership.status = MembershipStatus.ACTIVE
        membership.is_owner = False
        membership.supervisor_user_id = supervisor_user_id
        db.add(membership)
    else:
        membership = add_workspace_member(
            db,
            workspace_id=invitation.workspace_id,
            user=user,
            role=invitation.role,
            supervisor_user_id=supervisor_user_id,
        )

    invitation.status = InvitationStatus.ACCEPTED
    invitation.accepted_by = user.user_id
    invitation.accepted_at = _utc_now()
    db.add(invitation)
    add_audit_log(
        db,
        action="workspace.invitation_accept",
        entity_type="workspace_invitation",
        entity_id=invitation.invitation_id,
        actor_id=user.user_id,
        summary="接受团队成员邀请",
        details={
            "workspace_id": str(workspace.workspace_id),
            "role": membership.role.value,
            "supervisor_user_id": (
                str(membership.supervisor_user_id)
                if membership.supervisor_user_id
                else None
            ),
        },
    )
    return user, membership, workspace, invitation
