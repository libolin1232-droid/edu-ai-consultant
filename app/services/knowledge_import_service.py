from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.demo_data_guard import ensure_demo_data_allowed
from app.services.knowledge_import_common import (
    apply_pending_import,
    build_import_preview,
    classify_import_payloads,
)
from app.services.knowledge_seed_loader import load_seed_items


def preview_seed_import(db: Session) -> dict[str, Any]:
    ensure_demo_data_allowed()
    return build_import_preview(classify_import_payloads(db, load_seed_items()))


def apply_seed_import(db: Session, imported_by: UUID) -> dict[str, int | UUID | None]:
    ensure_demo_data_allowed()
    payloads = load_seed_items()
    return apply_pending_import(
        db=db,
        classified=classify_import_payloads(db, payloads),
        imported_by=imported_by,
        source_type="seed_markdown",
        source_name="内置 Markdown 种子资料",
    )
