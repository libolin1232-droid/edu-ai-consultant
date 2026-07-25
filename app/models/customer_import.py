from enum import Enum
from uuid import UUID, uuid4

from datetime import datetime

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base, TimestampMixin, WorkspaceScopedMixin


class CustomerImportBatchStatus(str, Enum):
    COMPLETED = "completed"
    PARTIALLY_REVERTED = "partially_reverted"
    REVERTED = "reverted"


class CustomerImportRecordStatus(str, Enum):
    CREATED = "created"
    SKIPPED = "skipped"
    INVALID = "invalid"
    REVERTED = "reverted"
    RETAINED = "retained"


class CustomerImportBatch(Base, TimestampMixin, WorkspaceScopedMixin):
    __tablename__ = "customer_import_batches"

    batch_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    preview_token_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    status: Mapped[CustomerImportBatchStatus] = mapped_column(
        SAEnum(CustomerImportBatchStatus, name="customer_import_batch_status"),
        nullable=False,
        default=CustomerImportBatchStatus.COMPLETED,
    )
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reverted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retained_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_by: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False, index=True
    )
    owner_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False, index=True
    )
    reverted_by: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=True
    )


class CustomerImportRecord(Base, TimestampMixin):
    __tablename__ = "customer_import_records"

    record_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("customer_import_batches.batch_id"), nullable=False, index=True
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[CustomerImportRecordStatus] = mapped_column(
        SAEnum(CustomerImportRecordStatus, name="customer_import_record_status"), nullable=False
    )
    customer_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=True, index=True
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class CustomerImportedFollowup(Base, TimestampMixin):
    __tablename__ = "customer_imported_followups"

    imported_followup_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("customer_import_batches.batch_id"), nullable=False, index=True
    )
    customer_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("customers.customer_id"), nullable=False, index=True
    )
    consultant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False, index=True
    )
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    source_column: Mapped[int] = mapped_column(Integer, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    date_accuracy: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    content: Mapped[str] = mapped_column(Text, nullable=False)
