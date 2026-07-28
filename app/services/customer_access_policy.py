from enum import Enum

from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.user import UserRole


class CustomerAction(str, Enum):
    VIEW = "view"
    EDIT = "edit"
    ASSIGN = "assign"


MANAGEMENT_ROLES = {
    UserRole.CONSULTANT_MANAGER,
    UserRole.PRINCIPAL,
    UserRole.ADMIN,
}


def customer_is_in_pool(customer: Customer) -> bool:
    return (
        customer.pool_manager_id is not None
        and customer.owner_id == customer.pool_manager_id
    )


def can_access_customer(
    actor: WorkspaceActor,
    customer: Customer,
    action: CustomerAction,
) -> bool:
    if customer.workspace_id != actor.workspace_id or customer.is_deleted:
        return False

    if action == CustomerAction.VIEW:
        if actor.role == UserRole.CONSULTANT:
            return customer.owner_id == actor.user_id
        return actor.role in MANAGEMENT_ROLES

    if action == CustomerAction.EDIT:
        if actor.role == UserRole.CONSULTANT:
            return customer.owner_id == actor.user_id
        if actor.role == UserRole.CONSULTANT_MANAGER:
            return customer.owner_id == actor.user_id
        if actor.role == UserRole.PRINCIPAL or actor.is_workspace_owner:
            return customer.owner_id == actor.user_id
        return False

    if action == CustomerAction.ASSIGN:
        return (
            actor.role == UserRole.CONSULTANT_MANAGER
            and customer_is_in_pool(customer)
            and customer.pool_manager_id == actor.user_id
        )

    return False
