from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class WorkspaceMemberHandoff(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "workspace_member_handoffs"

    handoff_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    departed_membership_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("workspace_memberships.membership_id"),
        nullable=False,
        index=True,
    )
    departed_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )
    receiving_manager_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )
    triggered_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="completed", index=True)
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    customer_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_task_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_appointment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WorkspaceMemberHandoffItem(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "workspace_member_handoff_items"
    __table_args__ = (
        UniqueConstraint("handoff_id", "customer_id", name="uq_handoff_customer"),
    )

    handoff_item_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    handoff_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("workspace_member_handoffs.handoff_id"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customers.customer_id"),
        nullable=False,
        index=True,
    )
    transfer_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("customer_owner_transfers.transfer_id"),
        nullable=False,
        index=True,
    )
    from_owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
    )
    to_owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.user_id"),
        nullable=False,
    )
    stage_at_handoff: Mapped[str] = mapped_column(String(40), nullable=False)
    pending_tasks_moved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_appointments_moved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
