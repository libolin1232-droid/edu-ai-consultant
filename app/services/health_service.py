from dataclasses import dataclass

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.base import Base


@dataclass(frozen=True)
class RuntimeReadiness:
    ready: bool
    database_status: str
    schema_status: str
    expected_table_count: int
    available_table_count: int


def inspect_runtime_readiness(db: Session) -> RuntimeReadiness:
    expected_tables = set(Base.metadata.tables)
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return RuntimeReadiness(
            ready=False,
            database_status="error",
            schema_status="unknown",
            expected_table_count=len(expected_tables),
            available_table_count=0,
        )

    try:
        available_tables = set(inspect(db.get_bind()).get_table_names())
    except SQLAlchemyError:
        return RuntimeReadiness(
            ready=False,
            database_status="ok",
            schema_status="error",
            expected_table_count=len(expected_tables),
            available_table_count=0,
        )

    schema_ready = expected_tables.issubset(available_tables)
    return RuntimeReadiness(
        ready=schema_ready,
        database_status="ok",
        schema_status="ok" if schema_ready else "incomplete",
        expected_table_count=len(expected_tables),
        available_table_count=len(expected_tables & available_tables),
    )
