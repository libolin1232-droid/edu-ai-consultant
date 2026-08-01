import os
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import app.db.base  # noqa: F401
from app.db.base_class import Base
from app.services.postgresql_isolation_test_service import (
    new_isolation_schema_name,
    validate_postgresql_isolation_test_url,
)
from tests.workspace_isolation_contract import run_workspace_isolation_contract


DATABASE_URL_ENV = "POSTGRES_ISOLATION_TEST_DATABASE_URL"


class PostgreSQLIsolationSafetyTestCase(unittest.TestCase):
    def test_only_dedicated_postgresql_test_database_is_allowed(self) -> None:
        accepted = validate_postgresql_isolation_test_url(
            "postgresql+psycopg://user:secret@localhost/edu_ai_isolation_test"
        )
        self.assertEqual(accepted.database, "edu_ai_isolation_test")

        for unsafe_url in (
            "sqlite:///local.db",
            "postgresql+psycopg://user:secret@localhost/postgres",
            "postgresql+psycopg://user:secret@localhost/edu_ai_production",
        ):
            with self.subTest(unsafe_url=unsafe_url):
                with self.assertRaises(RuntimeError):
                    validate_postgresql_isolation_test_url(unsafe_url)


@unittest.skipUnless(
    os.getenv(DATABASE_URL_ENV),
    f"Set {DATABASE_URL_ENV} to run the real PostgreSQL isolation acceptance.",
)
class PostgreSQLWorkspaceIsolationAcceptanceTestCase(unittest.TestCase):
    def test_workspace_contract_on_real_postgresql(self) -> None:
        database_url = os.environ[DATABASE_URL_ENV]
        safe_url = validate_postgresql_isolation_test_url(database_url)
        schema_name = new_isolation_schema_name()
        admin_engine = create_engine(safe_url, future=True, pool_pre_ping=True)
        scoped_engine = None
        try:
            with admin_engine.begin() as connection:
                connection.execute(text(f"CREATE SCHEMA {schema_name}"))

            scoped_engine = create_engine(
                safe_url,
                future=True,
                pool_pre_ping=True,
                connect_args={"options": f"-csearch_path={schema_name}"},
            )
            Base.metadata.create_all(scoped_engine)
            session_factory = sessionmaker(
                bind=scoped_engine,
                autoflush=False,
                autocommit=False,
                future=True,
            )
            result = run_workspace_isolation_contract(session_factory)
            self.assertEqual(result["isolated_aggregate_types"], 7)
        finally:
            if scoped_engine is not None:
                scoped_engine.dispose()
            with admin_engine.begin() as connection:
                connection.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))
            admin_engine.dispose()


if __name__ == "__main__":
    unittest.main()
