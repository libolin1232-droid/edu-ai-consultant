from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.user import User, UserRole, UserStatus
from app.services.knowledge_import_service import apply_seed_import


def queue_seed_import(db: Session) -> dict[str, Any]:
    importer = db.scalar(
        select(User)
        .where(
            User.role.in_([UserRole.CONSULTANT_MANAGER, UserRole.PRINCIPAL, UserRole.ADMIN]),
            User.status == UserStatus.ACTIVE,
        )
        .order_by(User.created_at.asc())
    )
    if not importer:
        raise RuntimeError("请先创建一个有效的管理账号，再导入知识资料。")
    return apply_seed_import(db, importer.user_id)


def main() -> None:
    db = SessionLocal()
    try:
        result = queue_seed_import(db)
        print(
            "Knowledge seed queued for review. "
            f"created={result['created']}, skipped={result['skipped']}, batch_id={result['batch_id']}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
