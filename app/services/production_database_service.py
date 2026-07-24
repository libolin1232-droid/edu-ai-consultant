from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from app.core.config import Settings, settings
from app.db.base import Base
from app.db.session import engine
from app.services.system_service import validate_runtime_config


@dataclass(frozen=True)
class ProductionDatabaseInitializationResult:
    dialect: str
    table_names: tuple[str, ...]


def validate_clean_production_target(
    *,
    config: Settings,
    dialect_name: str,
    existing_tables: Iterable[str],
) -> None:
    if config.app_env.strip().lower() not in {"production", "prod"}:
        raise RuntimeError("首次生产初始化只能在 APP_ENV=production 时执行。")
    validate_runtime_config(config)
    if dialect_name.strip().lower() != "postgresql":
        raise RuntimeError("首次生产初始化只允许使用 PostgreSQL，不能使用 SQLite。")

    tables = sorted(set(existing_tables))
    if tables:
        preview = ", ".join(tables[:8])
        suffix = "..." if len(tables) > 8 else ""
        raise RuntimeError(f"目标数据库已存在表，已拒绝初始化：{preview}{suffix}")


def initialize_clean_production_database(
    *,
    bind: Engine = engine,
    config: Settings = settings,
) -> ProductionDatabaseInitializationResult:
    existing_tables = inspect(bind).get_table_names()
    validate_clean_production_target(
        config=config,
        dialect_name=bind.dialect.name,
        existing_tables=existing_tables,
    )

    Base.metadata.create_all(bind=bind)
    created_tables = tuple(sorted(inspect(bind).get_table_names()))
    expected_tables = set(Base.metadata.tables)
    missing_tables = sorted(expected_tables - set(created_tables))
    if missing_tables:
        raise RuntimeError(f"生产数据库建表不完整：{', '.join(missing_tables)}")

    return ProductionDatabaseInitializationResult(
        dialect=bind.dialect.name,
        table_names=created_tables,
    )
