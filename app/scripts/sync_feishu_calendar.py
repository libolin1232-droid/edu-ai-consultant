import argparse

from sqlalchemy import select

import app.db.base  # noqa: F401
from app.core.config import settings
from app.db.session import SessionLocal
from app.db.workspace_scope import set_session_workspace
from app.models.calendar_sync import FeishuCalendarSyncStatus
from app.models.workspace import Workspace, WorkspaceStatus
from app.services.feishu_calendar_service import (
    enqueue_missing_appointment_syncs,
    process_calendar_syncs,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan and optionally sync formal appointments to Feishu Calendar."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Call Feishu Calendar instead of previewing the pending count.",
    )
    parser.add_argument(
        "--include-failed",
        action="store_true",
        help="Retry failed records in addition to pending records.",
    )
    args = parser.parse_args()

    if args.live and settings.feishu_calendar_mode.strip().lower() != "live":
        print("Feishu Calendar live mode is disabled; no events synced.")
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

    totals = {
        FeishuCalendarSyncStatus.PENDING: 0,
        FeishuCalendarSyncStatus.SYNCED: 0,
        FeishuCalendarSyncStatus.FAILED: 0,
    }
    newly_queued = 0
    for workspace_id in workspace_ids:
        db = SessionLocal()
        try:
            set_session_workspace(db, workspace_id)
            newly_queued += enqueue_missing_appointment_syncs(db)
            syncs = process_calendar_syncs(
                db,
                confirm_live=args.live,
                include_failed=args.include_failed,
            )
            for sync in syncs:
                totals[sync.status] += 1
        finally:
            db.close()

    if not args.live:
        print(
            "Feishu Calendar sync preview: "
            f"newly_queued={newly_queued}, pending={totals[FeishuCalendarSyncStatus.PENDING]}, "
            f"failed={totals[FeishuCalendarSyncStatus.FAILED]} "
            f"across {len(workspace_ids)} workspace(s)."
        )
        return 0
    print(
        "Feishu Calendar sync complete: "
        f"synced={totals[FeishuCalendarSyncStatus.SYNCED]}, "
        f"failed={totals[FeishuCalendarSyncStatus.FAILED]}."
    )
    return 1 if totals[FeishuCalendarSyncStatus.FAILED] else 0


if __name__ == "__main__":
    raise SystemExit(main())
