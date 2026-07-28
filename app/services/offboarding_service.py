from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.workspace_context import WorkspaceActor
from app.models.customer import Customer
from app.models.offboarding import WorkspaceMemberHandoff, WorkspaceMemberHandoffItem
from app.models.user import User, UserRole


def _handoff_is_visible(actor: WorkspaceActor, handoff: WorkspaceMemberHandoff) -> bool:
    if handoff.workspace_id != actor.workspace_id:
        return False
    if actor.role == UserRole.CONSULTANT_MANAGER and not actor.is_workspace_owner:
        return handoff.receiving_manager_id == actor.user_id
    return actor.role in {
        UserRole.CONSULTANT_MANAGER,
        UserRole.PRINCIPAL,
        UserRole.ADMIN,
    } or actor.is_workspace_owner


def _user_name(db: Session, user_id: UUID) -> str:
    user = db.get(User, user_id)
    return user.name if user else "未知成员"


def handoff_summary(db: Session, handoff: WorkspaceMemberHandoff) -> dict:
    return {
        "handoff_id": handoff.handoff_id,
        "workspace_id": handoff.workspace_id,
        "departed_user_id": handoff.departed_user_id,
        "departed_user_name": _user_name(db, handoff.departed_user_id),
        "receiving_manager_id": handoff.receiving_manager_id,
        "receiving_manager_name": _user_name(db, handoff.receiving_manager_id),
        "triggered_by": handoff.triggered_by,
        "triggered_by_name": _user_name(db, handoff.triggered_by),
        "status": handoff.status,
        "reason": handoff.reason,
        "customer_count": handoff.customer_count,
        "pending_task_count": handoff.pending_task_count,
        "active_appointment_count": handoff.active_appointment_count,
        "created_at": handoff.created_at,
    }


def list_member_handoffs(
    db: Session,
    *,
    actor: WorkspaceActor,
    limit: int,
) -> list[dict]:
    stmt = select(WorkspaceMemberHandoff).order_by(
        WorkspaceMemberHandoff.created_at.desc()
    )
    if actor.role == UserRole.CONSULTANT_MANAGER and not actor.is_workspace_owner:
        stmt = stmt.where(
            WorkspaceMemberHandoff.receiving_manager_id == actor.user_id
        )
    handoffs = db.scalars(stmt.limit(limit)).all()
    return [
        handoff_summary(db, handoff)
        for handoff in handoffs
        if _handoff_is_visible(actor, handoff)
    ]


def get_member_handoff(
    db: Session,
    *,
    actor: WorkspaceActor,
    handoff_id: UUID,
) -> dict | None:
    handoff = db.get(WorkspaceMemberHandoff, handoff_id)
    if not handoff or not _handoff_is_visible(actor, handoff):
        return None

    items = db.scalars(
        select(WorkspaceMemberHandoffItem)
        .where(WorkspaceMemberHandoffItem.handoff_id == handoff.handoff_id)
        .order_by(WorkspaceMemberHandoffItem.created_at.asc())
    ).all()
    item_rows = []
    for item in items:
        customer = db.get(Customer, item.customer_id)
        current_owner_id = customer.owner_id if customer else item.to_owner_id
        item_rows.append(
            {
                "handoff_item_id": item.handoff_item_id,
                "customer_id": item.customer_id,
                "customer_name": customer.parent_name if customer else "客户已归档",
                "stage_at_handoff": item.stage_at_handoff,
                "current_stage": customer.current_stage.value if customer else item.stage_at_handoff,
                "from_owner_id": item.from_owner_id,
                "from_owner_name": _user_name(db, item.from_owner_id),
                "receiving_manager_id": item.to_owner_id,
                "receiving_manager_name": _user_name(db, item.to_owner_id),
                "current_owner_id": current_owner_id,
                "current_owner_name": _user_name(db, current_owner_id),
                "current_pool_manager_id": customer.pool_manager_id if customer else None,
                "pending_tasks_moved": item.pending_tasks_moved,
                "active_appointments_moved": item.active_appointments_moved,
                "transferred_at": item.created_at,
            }
        )
    return {
        **handoff_summary(db, handoff),
        "items": item_rows,
    }
