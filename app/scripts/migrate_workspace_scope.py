from sqlalchemy import inspect, select, text

import app.db.base  # noqa: F401
from app.db.session import SessionLocal, engine
from app.models.user import User, UserRole
from app.models.workspace import Workspace, WorkspaceMembership, WorkspaceType
from app.services.workspace_service import add_workspace_member, create_workspace


SCOPED_TABLES = (
    "customers",
    "manual_tasks",
    "customer_import_batches",
    "notification_deliveries",
    "knowledge_import_batches",
    "knowledge_usage_events",
)
DEMO_MOBILES = {
    "13800000000",
    "13800000001",
    "13800000002",
    "13800000003",
}


def _uuid_sql_type() -> str:
    return "UUID" if engine.dialect.name == "postgresql" else "CHAR(32)"


def _add_workspace_columns() -> None:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    uuid_type = _uuid_sql_type()
    statements: list[str] = []

    if "customers" in table_names:
        customer_columns = {
            column["name"] for column in inspector.get_columns("customers")
        }
        if "workspace_id" not in customer_columns:
            statements.append(
                f"ALTER TABLE customers ADD COLUMN workspace_id {uuid_type}"
            )
        if "pool_manager_id" not in customer_columns:
            statements.append(
                f"ALTER TABLE customers ADD COLUMN pool_manager_id {uuid_type}"
            )

    for table_name in (
        "manual_tasks",
        "customer_import_batches",
        "notification_deliveries",
        "knowledge_import_batches",
        "knowledge_usage_events",
    ):
        if table_name not in table_names:
            continue
        columns = {
            column["name"] for column in inspector.get_columns(table_name)
        }
        if "workspace_id" not in columns:
            statements.append(
                f"ALTER TABLE {table_name} ADD COLUMN workspace_id {uuid_type}"
            )

    if "knowledge_items" in table_names:
        knowledge_columns = {
            column["name"] for column in inspector.get_columns("knowledge_items")
        }
        if "workspace_id" not in knowledge_columns:
            statements.append(
                f"ALTER TABLE knowledge_items ADD COLUMN workspace_id {uuid_type}"
            )
        if "is_global_default" not in knowledge_columns:
            statements.append(
                "ALTER TABLE knowledge_items "
                "ADD COLUMN is_global_default BOOLEAN NOT NULL DEFAULT FALSE"
            )

    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def _ensure_legacy_workspace() -> Workspace | None:
    db = SessionLocal()
    try:
        users = list(db.scalars(select(User).order_by(User.created_at.asc())).all())
        if not users:
            return None

        workspace = db.scalar(select(Workspace).order_by(Workspace.created_at.asc()))
        if workspace is None:
            workspace_name = (
                "本校区演示空间"
                if {user.mobile for user in users}.issubset(DEMO_MOBILES)
                else "默认机构"
            )
            workspace = create_workspace(
                db,
                name=workspace_name,
                workspace_type=WorkspaceType.TEAM,
            )

        existing_user_ids = set(
            db.scalars(
                select(WorkspaceMembership.user_id).where(
                    WorkspaceMembership.workspace_id == workspace.workspace_id
                )
            ).all()
        )
        manager = next(
            (
                user
                for user in users
                if user.role == UserRole.CONSULTANT_MANAGER
            ),
            None,
        )
        owner = next(
            (user for user in users if user.role == UserRole.ADMIN),
            users[0],
        )
        for user in users:
            if user.user_id in existing_user_ids:
                continue
            add_workspace_member(
                db,
                workspace_id=workspace.workspace_id,
                user=user,
                role=user.role,
                is_owner=user.user_id == owner.user_id,
                supervisor_user_id=(
                    manager.user_id
                    if manager is not None and user.role == UserRole.CONSULTANT
                    else None
                ),
            )
        db.commit()
        db.refresh(workspace)
        return workspace
    finally:
        db.close()


def _backfill_workspace_id(workspace: Workspace | None) -> None:
    if workspace is None:
        return
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    stored_workspace_id = (
        str(workspace.workspace_id)
        if engine.dialect.name == "postgresql"
        else workspace.workspace_id.hex
    )
    with engine.begin() as connection:
        for table_name in SCOPED_TABLES:
            if table_name not in table_names:
                continue
            columns = {
                column["name"] for column in inspector.get_columns(table_name)
            }
            if "workspace_id" not in columns:
                continue
            connection.execute(
                text(
                    f"UPDATE {table_name} "
                    "SET workspace_id = :workspace_id "
                    "WHERE workspace_id IS NULL"
                ),
                {"workspace_id": stored_workspace_id},
            )
        if "knowledge_items" in table_names:
            knowledge_columns = {
                column["name"] for column in inspector.get_columns("knowledge_items")
            }
            if {"workspace_id", "is_global_default"}.issubset(knowledge_columns):
                connection.execute(
                    text(
                        "UPDATE knowledge_items "
                        "SET workspace_id = :workspace_id "
                        "WHERE workspace_id IS NULL "
                        "AND is_global_default = FALSE"
                    ),
                    {"workspace_id": stored_workspace_id},
                )


def _ensure_workspace_indexes() -> None:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table_name in SCOPED_TABLES:
            if table_name not in table_names:
                continue
            columns = {
                column["name"] for column in inspector.get_columns(table_name)
            }
            if "workspace_id" not in columns:
                continue
            connection.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS ix_{table_name}_workspace_id "
                    f"ON {table_name} (workspace_id)"
                )
            )
        if "knowledge_items" in table_names:
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_knowledge_items_workspace_id "
                    "ON knowledge_items (workspace_id)"
                )
            )
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_knowledge_items_is_global_default "
                    "ON knowledge_items (is_global_default)"
                )
            )


def migrate_workspace_scope_schema() -> None:
    _add_workspace_columns()
    workspace = _ensure_legacy_workspace()
    _backfill_workspace_id(workspace)
    _ensure_workspace_indexes()


if __name__ == "__main__":
    migrate_workspace_scope_schema()
