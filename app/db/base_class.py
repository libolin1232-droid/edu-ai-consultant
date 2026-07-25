from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class WorkspaceScopedMixin:
    @declared_attr
    def workspace_id(cls) -> Mapped[UUID]:
        return mapped_column(
            PGUUID(as_uuid=True),
            ForeignKey("workspaces.workspace_id"),
            nullable=False,
            index=True,
        )


class WorkspaceVisibleMixin:
    @declared_attr
    def workspace_id(cls) -> Mapped[UUID | None]:
        return mapped_column(
            PGUUID(as_uuid=True),
            ForeignKey("workspaces.workspace_id"),
            nullable=True,
            index=True,
        )

    @declared_attr
    def is_global_default(cls) -> Mapped[bool]:
        return mapped_column(Boolean, nullable=False, default=False, index=True)


class UUIDPrimaryKeyMixin:
    id: Mapped[str] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
