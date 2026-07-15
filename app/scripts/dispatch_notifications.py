import argparse

from sqlalchemy import select

import app.db.base  # noqa: F401
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.notification import NotificationStatus
from app.models.user import User, UserRole, UserStatus
from app.services.notification_service import (
    build_due_notification_candidates,
    dispatch_notifications,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan and optionally send due Feishu notifications.")
    parser.add_argument("--live", action="store_true", help="Send messages instead of previewing the due count.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        operator = db.scalar(
            select(User)
            .where(
                User.role.in_([UserRole.CONSULTANT_MANAGER, UserRole.PRINCIPAL, UserRole.ADMIN]),
                User.status == UserStatus.ACTIVE,
            )
            .order_by(User.created_at.asc())
            .limit(1)
        )
        if not operator:
            print("No active management account; notification scan skipped.")
            return 0

        candidates = build_due_notification_candidates(db, operator)
        if not args.live:
            print(f"Notification scan preview: {len(candidates)} due and sendable message(s).")
            return 0
        if settings.feishu_notification_mode.strip().lower() != "live":
            print("Live mode is disabled; no messages sent.")
            return 2

        deliveries = dispatch_notifications(db, candidates, confirm_live=True)
        sent = sum(item.status == NotificationStatus.SENT for item in deliveries)
        failed = sum(item.status == NotificationStatus.FAILED for item in deliveries)
        skipped = sum(item.status == NotificationStatus.SKIPPED for item in deliveries)
        print(f"Notification scan complete: sent={sent}, failed={failed}, skipped={skipped}.")
        return 1 if failed else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
