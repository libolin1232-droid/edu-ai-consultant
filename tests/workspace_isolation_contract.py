from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.security import hash_password
from app.db.workspace_scope import ALLOW_GLOBAL_DEFAULT_WRITES, set_session_workspace
from app.models.customer import Customer, LeadSource
from app.models.customer_import import CustomerImportBatch
from app.models.knowledge import (
    KnowledgeImportBatch,
    KnowledgeItem,
    KnowledgeItemType,
    KnowledgeReviewStatus,
)
from app.models.knowledge_usage import KnowledgeUsageEvent, KnowledgeUsageEventType
from app.models.manual_task import ManualTask, ManualTaskPriority
from app.models.notification import NotificationDelivery, NotificationScene, NotificationStatus
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import WorkspaceType
from app.services.workspace_service import add_workspace_member, create_workspace


def _seed_workspace(session_factory, *, workspace_id, user_id, label: str) -> None:
    db = session_factory()
    try:
        set_session_workspace(db, workspace_id)
        knowledge = KnowledgeItem(
            item_type=KnowledgeItemType.SALES,
            title=f"{label} knowledge",
            category="workspace",
            content=f"{label} only",
            review_status=KnowledgeReviewStatus.PUBLISHED,
            is_active=True,
        )
        db.add(knowledge)
        db.flush()
        db.add_all(
            [
                Customer(
                    parent_name=f"{label} parent",
                    student_grade="grade-7",
                    intent_subject="math",
                    lead_source=LeadSource.OTHER,
                    phone=f"1390000000{1 if label == 'A' else 2}",
                    owner_id=user_id,
                ),
                ManualTask(
                    title=f"{label} task",
                    priority=ManualTaskPriority.MEDIUM,
                    due_at=datetime.now(timezone.utc) + timedelta(days=1),
                    assigned_to=user_id,
                    created_by=user_id,
                ),
                CustomerImportBatch(
                    source_type="xlsx",
                    source_name=f"{label} customer import",
                    preview_token_digest=f"{label.lower()}-customer-import-digest",
                    imported_by=user_id,
                    owner_id=user_id,
                ),
                KnowledgeImportBatch(
                    source_type="markdown",
                    source_name=f"{label} knowledge import",
                    imported_by=user_id,
                ),
                NotificationDelivery(
                    scene=NotificationScene.OVERDUE_FOLLOWUP,
                    recipient_user_id=user_id,
                    title=f"{label} notification",
                    content=f"{label} only",
                    status=NotificationStatus.PREVIEW,
                    dedupe_key=f"{label.lower()}-notification",
                ),
                KnowledgeUsageEvent(
                    knowledge_id=knowledge.knowledge_id,
                    event_type=KnowledgeUsageEventType.COPIED,
                    recorded_by=user_id,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()


def _workspace_snapshot(session_factory, workspace_id) -> dict[str, list[str]]:
    db = session_factory()
    try:
        set_session_workspace(db, workspace_id)
        return {
            "customers": list(db.scalars(select(Customer.parent_name)).all()),
            "tasks": list(db.scalars(select(ManualTask.title)).all()),
            "customer_imports": list(db.scalars(select(CustomerImportBatch.source_name)).all()),
            "knowledge_imports": list(db.scalars(select(KnowledgeImportBatch.source_name)).all()),
            "notifications": list(db.scalars(select(NotificationDelivery.title)).all()),
            "knowledge": sorted(db.scalars(select(KnowledgeItem.title)).all()),
            "knowledge_usage": [
                str(value)
                for value in db.scalars(select(KnowledgeUsageEvent.knowledge_id)).all()
            ],
        }
    finally:
        db.close()


def run_workspace_isolation_contract(session_factory: sessionmaker) -> dict[str, int]:
    setup_db = session_factory()
    try:
        user = User(
            name="Isolation User",
            mobile="13890000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("isolation-test"),
        )
        setup_db.add(user)
        setup_db.flush()
        workspace_a = create_workspace(
            setup_db,
            name="Workspace A",
            workspace_type=WorkspaceType.TEAM,
        )
        workspace_b = create_workspace(
            setup_db,
            name="Workspace B",
            workspace_type=WorkspaceType.PERSONAL,
        )
        for workspace in (workspace_a, workspace_b):
            add_workspace_member(
                setup_db,
                workspace_id=workspace.workspace_id,
                user=user,
                role=UserRole.CONSULTANT,
                is_owner=True,
            )
        setup_db.commit()
        user_id = user.user_id
        workspace_a_id = workspace_a.workspace_id
        workspace_b_id = workspace_b.workspace_id
    finally:
        setup_db.close()

    _seed_workspace(
        session_factory,
        workspace_id=workspace_a_id,
        user_id=user_id,
        label="A",
    )
    _seed_workspace(
        session_factory,
        workspace_id=workspace_b_id,
        user_id=user_id,
        label="B",
    )

    global_db = session_factory()
    try:
        global_db.info[ALLOW_GLOBAL_DEFAULT_WRITES] = True
        global_db.add(
            KnowledgeItem(
                item_type=KnowledgeItemType.SALES,
                title="Global knowledge",
                category="default",
                content="Read only in every workspace",
                review_status=KnowledgeReviewStatus.PUBLISHED,
                is_active=True,
                is_global_default=True,
            )
        )
        global_db.commit()
    finally:
        global_db.close()

    snapshot_a = _workspace_snapshot(session_factory, workspace_a_id)
    snapshot_b = _workspace_snapshot(session_factory, workspace_b_id)
    expected_singletons = {
        "customers": "parent",
        "tasks": "task",
        "customer_imports": "customer import",
        "knowledge_imports": "knowledge import",
        "notifications": "notification",
    }
    for key, suffix in expected_singletons.items():
        if snapshot_a[key] != [f"A {suffix}"]:
            raise AssertionError(f"Workspace A leaked or lost {key}: {snapshot_a[key]}")
        if snapshot_b[key] != [f"B {suffix}"]:
            raise AssertionError(f"Workspace B leaked or lost {key}: {snapshot_b[key]}")
    if snapshot_a["knowledge"] != ["A knowledge", "Global knowledge"]:
        raise AssertionError(f"Workspace A knowledge scope failed: {snapshot_a['knowledge']}")
    if snapshot_b["knowledge"] != ["B knowledge", "Global knowledge"]:
        raise AssertionError(f"Workspace B knowledge scope failed: {snapshot_b['knowledge']}")
    if len(snapshot_a["knowledge_usage"]) != 1 or len(snapshot_b["knowledge_usage"]) != 1:
        raise AssertionError("Knowledge usage events must be isolated by workspace.")
    if snapshot_a["knowledge_usage"] == snapshot_b["knowledge_usage"]:
        raise AssertionError("Knowledge usage events leaked across workspaces.")

    blocked_db = session_factory()
    try:
        set_session_workspace(blocked_db, workspace_b_id)
        blocked_db.add(
            NotificationDelivery(
                workspace_id=workspace_a_id,
                scene=NotificationScene.OVERDUE_FOLLOWUP,
                recipient_user_id=user_id,
                title="Cross-workspace write",
                content="must fail",
                status=NotificationStatus.PREVIEW,
                dedupe_key="cross-workspace-write",
            )
        )
        try:
            blocked_db.commit()
        except RuntimeError:
            blocked_db.rollback()
        else:
            raise AssertionError("Cross-workspace writes were not blocked.")
    finally:
        blocked_db.close()

    unscoped_db = session_factory()
    try:
        unscoped_db.add(
            ManualTask(
                title="Unscoped write",
                priority=ManualTaskPriority.MEDIUM,
                due_at=datetime.now(timezone.utc) + timedelta(days=1),
                assigned_to=user_id,
                created_by=user_id,
            )
        )
        try:
            unscoped_db.commit()
        except RuntimeError:
            unscoped_db.rollback()
        else:
            raise AssertionError("Workspace data was written without an active workspace.")
    finally:
        unscoped_db.close()

    return {
        "workspaces": 2,
        "isolated_aggregate_types": 7,
        "blocked_cross_workspace_writes": 1,
        "blocked_unscoped_writes": 1,
    }
