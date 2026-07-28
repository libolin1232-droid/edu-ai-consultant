from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.offboarding import WorkspaceMemberHandoff, WorkspaceMemberHandoffItem
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceType,
)
from app.services.customer_service import move_customer_to_manager_pool
from app.services.system_service import add_audit_log
from app.services.workspace_service import get_active_membership


def manageable_member_roles(actor: WorkspaceActor) -> set[UserRole]:
    if actor.is_workspace_owner or actor.role == UserRole.ADMIN:
        return set(UserRole)
    if actor.role == UserRole.PRINCIPAL:
        return {UserRole.CONSULTANT_MANAGER, UserRole.CONSULTANT}
    if actor.role == UserRole.CONSULTANT_MANAGER:
        return {UserRole.CONSULTANT}
    return set()


def deactivate_workspace_member(
    db: Session,
    *,
    actor: WorkspaceActor,
    membership: WorkspaceMembership,
) -> int:
    if membership.workspace_id != actor.workspace_id:
        raise ValueError("不能停用其他工作空间的成员。")
    if membership.user_id == actor.user_id:
        raise ValueError("不能停用当前登录账号。")
    if membership.is_owner:
        raise ValueError("机构所有者不能直接停用，请先完成所有者交接。")
    if membership.status == MembershipStatus.INACTIVE:
        return 0
    if (
        actor.role == UserRole.CONSULTANT_MANAGER
        and not actor.is_workspace_owner
        and (
            membership.role != UserRole.CONSULTANT
            or membership.supervisor_user_id != actor.user_id
        )
    ):
        raise ValueError("主管只能停用自己的直属咨询师。")

    if membership.role == UserRole.CONSULTANT_MANAGER:
        active_report = db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == actor.workspace_id,
                WorkspaceMembership.supervisor_user_id == membership.user_id,
                WorkspaceMembership.role == UserRole.CONSULTANT,
                WorkspaceMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if active_report:
            raise ValueError("该主管仍有在职咨询师，请先调整直属主管后再停用。")

    moved_customers = 0
    handoff = None
    if membership.role == UserRole.CONSULTANT:
        if not membership.supervisor_user_id:
            raise ValueError("该咨询师尚未配置直属主管，不能执行自动离职交接。")
        supervisor_membership = get_active_membership(
            db,
            workspace_id=actor.workspace_id,
            user_id=membership.supervisor_user_id,
        )
        if (
            not supervisor_membership
            or supervisor_membership.role != UserRole.CONSULTANT_MANAGER
        ):
            raise ValueError("直属主管不可用，请先调整组织关系。")

        handoff_reason = "咨询师离职，系统自动交接至直属主管资源池"
        handoff = WorkspaceMemberHandoff(
            departed_membership_id=membership.membership_id,
            departed_user_id=membership.user_id,
            receiving_manager_id=membership.supervisor_user_id,
            triggered_by=actor.user_id,
            status="completed",
            reason=handoff_reason,
        )
        db.add(handoff)
        db.flush()

        customers = db.scalars(
            select(Customer).where(
                Customer.owner_id == membership.user_id,
                Customer.is_deleted.is_(False),
            )
        ).all()
        pending_task_count = 0
        active_appointment_count = 0
        for customer in customers:
            stage_at_handoff = customer.current_stage.value
            result = move_customer_to_manager_pool(
                db,
                customer=customer,
                manager_id=membership.supervisor_user_id,
                changed_by=actor.user_id,
                reason=handoff_reason,
            )
            pending_task_count += result.pending_tasks_moved
            active_appointment_count += result.active_appointments_moved
            db.add(
                WorkspaceMemberHandoffItem(
                    handoff_id=handoff.handoff_id,
                    customer_id=customer.customer_id,
                    transfer_id=result.transfer.transfer_id,
                    from_owner_id=membership.user_id,
                    to_owner_id=membership.supervisor_user_id,
                    stage_at_handoff=stage_at_handoff,
                    pending_tasks_moved=result.pending_tasks_moved,
                    active_appointments_moved=result.active_appointments_moved,
                )
            )
        moved_customers = len(customers)
        handoff.customer_count = moved_customers
        handoff.pending_task_count = pending_task_count
        handoff.active_appointment_count = active_appointment_count
        db.add(handoff)

    membership.status = MembershipStatus.INACTIVE
    db.add(membership)
    add_audit_log(
        db,
        action="workspace.member_deactivate",
        entity_type="workspace_membership",
        entity_id=membership.membership_id,
        actor_id=actor.user_id,
        summary="停用工作空间成员",
        details={
            "workspace_id": str(actor.workspace_id),
            "user_id": str(membership.user_id),
            "role": membership.role.value,
            "customers_moved_to_manager_pool": moved_customers,
            "handoff_id": str(handoff.handoff_id) if handoff else None,
        },
    )
    return moved_customers


def set_consultant_supervisor(
    db: Session,
    *,
    actor: WorkspaceActor,
    membership: WorkspaceMembership,
    supervisor_user_id,
) -> WorkspaceMembership:
    if actor.workspace_type != WorkspaceType.TEAM:
        raise ValueError("个人工作空间不设置直属主管。")
    if membership.workspace_id != actor.workspace_id:
        raise ValueError("不能调整其他工作空间的组织关系。")
    if (
        membership.role != UserRole.CONSULTANT
        or membership.status != MembershipStatus.ACTIVE
    ):
        raise ValueError("只有当前团队内启用中的咨询师可以设置直属主管。")
    if membership.user_id == supervisor_user_id:
        raise ValueError("咨询师不能把自己设置为直属主管。")

    supervisor = db.get(User, supervisor_user_id)
    supervisor_membership = get_active_membership(
        db,
        workspace_id=actor.workspace_id,
        user_id=supervisor_user_id,
    )
    if (
        not supervisor
        or supervisor.status != UserStatus.ACTIVE
        or not supervisor_membership
        or supervisor_membership.role != UserRole.CONSULTANT_MANAGER
    ):
        raise ValueError("直属主管必须是当前团队内启用中的主管。")

    if actor.role == UserRole.CONSULTANT_MANAGER and not actor.is_workspace_owner:
        if supervisor_user_id != actor.user_id:
            raise ValueError("主管只能将咨询师设置为自己的直属成员。")
        if membership.supervisor_user_id not in {None, actor.user_id}:
            raise ValueError("该咨询师属于其他主管，请由校长或机构所有者调整。")

    previous_supervisor_id = membership.supervisor_user_id
    membership.supervisor_user_id = supervisor_user_id
    db.add(membership)
    add_audit_log(
        db,
        action="workspace.member_supervisor_update",
        entity_type="workspace_membership",
        entity_id=membership.membership_id,
        actor_id=actor.user_id,
        summary="调整咨询师直属主管",
        details={
            "workspace_id": str(actor.workspace_id),
            "user_id": str(membership.user_id),
            "supervisor_before": (
                str(previous_supervisor_id) if previous_supervisor_id else None
            ),
            "supervisor_after": str(supervisor_user_id),
        },
    )
    return membership


def change_workspace_member_role(
    db: Session,
    *,
    actor: WorkspaceActor,
    membership: WorkspaceMembership,
    new_role: UserRole,
) -> WorkspaceMembership:
    if membership.workspace_id != actor.workspace_id:
        raise ValueError("不能修改其他工作空间的成员角色。")
    if membership.role == new_role:
        return membership
    if membership.is_owner:
        raise ValueError("机构所有者的角色不能直接修改，请先完成所有者交接。")
    if new_role == UserRole.CONSULTANT:
        raise ValueError("改为咨询师前必须配置直属主管，请通过成员邀请流程重新加入。")

    if membership.role == UserRole.CONSULTANT:
        active_customer = db.scalar(
            select(Customer).where(
                Customer.owner_id == membership.user_id,
                Customer.is_deleted.is_(False),
            )
        )
        if active_customer:
            raise ValueError("该咨询师仍有负责客户，请先完成离职交接后再修改角色。")
        membership.supervisor_user_id = None

    if membership.role == UserRole.CONSULTANT_MANAGER:
        active_report = db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == actor.workspace_id,
                WorkspaceMembership.supervisor_user_id == membership.user_id,
                WorkspaceMembership.role == UserRole.CONSULTANT,
                WorkspaceMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if active_report:
            raise ValueError("该主管仍有在职咨询师，请先调整直属主管后再修改角色。")

    previous_role = membership.role
    membership.role = new_role
    db.add(membership)
    add_audit_log(
        db,
        action="workspace.member_role_update",
        entity_type="workspace_membership",
        entity_id=membership.membership_id,
        actor_id=actor.user_id,
        summary="修改工作空间成员角色",
        details={
            "workspace_id": str(actor.workspace_id),
            "user_id": str(membership.user_id),
            "role_before": previous_role.value,
            "role_after": new_role.value,
        },
    )
    return membership


def transfer_workspace_ownership(
    db: Session,
    *,
    actor: WorkspaceActor,
    new_owner_user_id,
    confirm_workspace_name: str,
) -> tuple[WorkspaceMembership, WorkspaceMembership, User]:
    if actor.workspace_type != WorkspaceType.TEAM:
        raise ValueError("个人工作空间不能转让所有权。")
    if not actor.is_workspace_owner:
        raise PermissionError("只有当前机构所有者可以执行所有权交接。")
    if confirm_workspace_name.strip() != actor.workspace_name:
        raise ValueError("机构名称确认不一致，所有权交接未执行。")
    if new_owner_user_id == actor.user_id:
        raise ValueError("新所有者不能与当前所有者相同。")

    db.scalar(
        select(Workspace)
        .where(Workspace.workspace_id == actor.workspace_id)
        .with_for_update()
    )
    owners = list(
        db.scalars(
            select(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == actor.workspace_id,
                WorkspaceMembership.is_owner.is_(True),
            )
            .with_for_update()
        ).all()
    )
    if len(owners) != 1 or owners[0].user_id != actor.user_id:
        raise ValueError("当前机构所有者数据异常，请先由系统管理员检查。")

    new_owner_membership = db.scalar(
        select(WorkspaceMembership)
        .where(
            WorkspaceMembership.workspace_id == actor.workspace_id,
            WorkspaceMembership.user_id == new_owner_user_id,
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
        )
        .with_for_update()
    )
    new_owner = db.get(User, new_owner_user_id)
    if (
        not new_owner_membership
        or not new_owner
        or new_owner.status != UserStatus.ACTIVE
    ):
        raise ValueError("新所有者必须是当前团队内启用中的成员。")

    previous_owner_membership = owners[0]
    previous_owner_membership.is_owner = False
    new_owner_membership.is_owner = True
    db.add(previous_owner_membership)
    db.add(new_owner_membership)
    db.flush()
    add_audit_log(
        db,
        action="workspace.owner_transfer",
        entity_type="workspace",
        entity_id=actor.workspace_id,
        actor_id=actor.user_id,
        summary="交接机构所有者",
        details={
            "workspace_id": str(actor.workspace_id),
            "previous_owner_user_id": str(actor.user_id),
            "new_owner_user_id": str(new_owner_user_id),
            "new_owner_role": new_owner_membership.role.value,
        },
    )
    return previous_owner_membership, new_owner_membership, new_owner
