from sqlalchemy import inspect, text

from app.db.session import engine


def migrate_customer_import_schema() -> None:
    inspector = inspect(engine)
    if "customer_import_batches" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("customer_import_batches")}
    if "preview_token_digest" not in columns:
        with engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE customer_import_batches ADD COLUMN preview_token_digest VARCHAR(64)")
            )
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "ix_customer_import_batches_preview_token_digest "
                "ON customer_import_batches (preview_token_digest)"
            )
        )


if __name__ == "__main__":
    migrate_customer_import_schema()
