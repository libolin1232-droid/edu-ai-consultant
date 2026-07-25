from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.db.workspace_scope import WORKSPACE_ID_KEY, set_session_workspace
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import MembershipStatus, WorkspaceMembership
from app.services.knowledge_import_service import apply_seed_import


def queue_seed_import(db: Session) -> dict[str, Any]:
    workspace_id = db.info.get(WORKSPACE_ID_KEY)
    stmt = (
        select(User, WorkspaceMembership)
        .join(
            WorkspaceMembership,
            WorkspaceMembership.user_id == User.user_id,
        )
        .where(
            WorkspaceMembership.role.in_(
                [UserRole.CONSULTANT_MANAGER, UserRole.PRINCIPAL, UserRole.ADMIN]
            ),
            WorkspaceMembership.status == MembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
        .order_by(User.created_at.asc())
    )
    if workspace_id:
        stmt = stmt.where(WorkspaceMembership.workspace_id == workspace_id)
    row = db.execute(stmt.limit(1)).one_or_none()
    if not row:
        raise RuntimeError("请先创建一个有效的管理账号，再导入知识资料。")
    importer, membership = row
    if workspace_id is None:
        set_session_workspace(db, membership.workspace_id)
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
