from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.user import UserRole
from app.models.workspace import MembershipStatus, WorkspaceMembership
from app.services.customer_service import move_customer_to_manager_pool
from app.services.system_service import add_audit_log
from app.services.workspace_service import get_active_membership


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
    if membership.status == MembershipStatus.INACTIVE:
        return 0

    moved_customers = 0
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

        customers = db.scalars(
            select(Customer).where(
                Customer.owner_id == membership.user_id,
                Customer.is_deleted.is_(False),
            )
        ).all()
        for customer in customers:
            move_customer_to_manager_pool(
                db,
                customer=customer,
                manager_id=membership.supervisor_user_id,
                changed_by=actor.user_id,
                reason="咨询师离职，系统自动交接至直属主管资源池",
            )
        moved_customers = len(customers)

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
        },
    )
    return moved_customers
