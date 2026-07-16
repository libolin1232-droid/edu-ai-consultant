from sqlalchemy import inspect, text

from app.db.session import engine


def migrate_customer_profile_schema() -> None:
    inspector = inspect(engine)
    if "customers" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("customers")}
    if "target_course_type" in columns:
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE customers ADD COLUMN target_course_type VARCHAR(30)"))


if __name__ == "__main__":
    migrate_customer_profile_schema()
