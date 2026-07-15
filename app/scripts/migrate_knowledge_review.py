from sqlalchemy import inspect, text

from app.db.base import Base
from app.db.session import engine


SQLITE_COLUMNS = {
    "review_status": "VARCHAR(32) NOT NULL DEFAULT 'PUBLISHED'",
    "import_batch_id": "CHAR(32)",
    "review_notes": "TEXT",
    "reviewed_by": "CHAR(32)",
    "reviewed_at": "DATETIME",
    "published_by": "CHAR(32)",
    "published_at": "DATETIME",
}


def migrate_knowledge_review_schema() -> None:
    Base.metadata.tables["knowledge_import_batches"].create(bind=engine, checkfirst=True)
    if engine.dialect.name != "sqlite":
        return
    inspector = inspect(engine)
    if "knowledge_items" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("knowledge_items")}
    with engine.begin() as connection:
        for name, definition in SQLITE_COLUMNS.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE knowledge_items ADD COLUMN {name} {definition}"))
        connection.execute(
            text("UPDATE knowledge_items SET review_status = 'PUBLISHED' WHERE review_status IS NULL")
        )


def main() -> None:
    migrate_knowledge_review_schema()


if __name__ == "__main__":
    main()
