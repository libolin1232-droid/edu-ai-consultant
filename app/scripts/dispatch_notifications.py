import argparse

from sqlalchemy import select

import app.db.base  # noqa: F401
from app.core.config import settings
from app.core.workspace_context import WorkspaceActor
from app.db.session import SessionLocal
from app.db.workspace_scope import set_session_workspace
from app.models.notification import NotificationStatus
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
)
from app.services.notification_service import (
    build_due_notification_candidates,
    dispatch_notifications,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan and optionally send due Feishu notifications.")
    parser.add_argument("--live", action="store_true", help="Send messages instead of previewing the due count.")
    args = parser.parse_args()

    if args.live and settings.feishu_notification_mode.strip().lower() != "live":
        print("Live mode is disabled; no messages sent.")
        return 2

    discovery_db = SessionLocal()
    try:
        workspace_ids = list(
            discovery_db.scalars(
                select(Workspace.workspace_id).where(
                    Workspace.status == WorkspaceStatus.ACTIVE
                )
            ).all()
        )
    finally:
        discovery_db.close()

    due_count = 0
    sent = 0
    failed = 0
    skipped = 0
    for workspace_id in workspace_ids:
        db = SessionLocal()
        try:
            set_session_workspace(db, workspace_id)
            row = db.execute(
                select(User, WorkspaceMembership, Workspace)
                .join(
                    WorkspaceMembership,
                    WorkspaceMembership.user_id == User.user_id,
                )
                .join(
                    Workspace,
                    Workspace.workspace_id == WorkspaceMembership.workspace_id,
                )
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.role.in_(
                        [
                            UserRole.CONSULTANT_MANAGER,
                            UserRole.PRINCIPAL,
                            UserRole.ADMIN,
                        ]
                    ),
                    WorkspaceMembership.status == MembershipStatus.ACTIVE,
                    User.status == UserStatus.ACTIVE,
                )
                .order_by(WorkspaceMembership.created_at.asc())
                .limit(1)
            ).one_or_none()
            if not row:
                continue
            user, membership, workspace = row
            actor = WorkspaceActor(
                user=user,
                membership=membership,
                workspace=workspace,
            )
            candidates = build_due_notification_candidates(db, actor)
            due_count += len(candidates)
            if not args.live:
                continue
            deliveries = dispatch_notifications(
                db,
                candidates,
                confirm_live=True,
            )
            sent += sum(item.status == NotificationStatus.SENT for item in deliveries)
            failed += sum(item.status == NotificationStatus.FAILED for item in deliveries)
            skipped += sum(item.status == NotificationStatus.SKIPPED for item in deliveries)
        finally:
            db.close()

    if not args.live:
        print(
            f"Notification scan preview: {due_count} due and sendable message(s) "
            f"across {len(workspace_ids)} workspace(s)."
        )
        return 0
    print(
        "Notification scan complete: "
        f"sent={sent}, failed={failed}, skipped={skipped}."
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
