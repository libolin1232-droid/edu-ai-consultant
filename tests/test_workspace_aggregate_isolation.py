import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.db.base_class import Base
from tests.workspace_isolation_contract import run_workspace_isolation_contract


class WorkspaceAggregateIsolationTestCase(unittest.TestCase):
    def test_all_business_aggregate_roots_are_workspace_isolated(self) -> None:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            future=True,
        )
        try:
            result = run_workspace_isolation_contract(session_factory)
        finally:
            Base.metadata.drop_all(engine)
            engine.dispose()

        self.assertEqual(result["workspaces"], 2)
        self.assertEqual(result["isolated_aggregate_types"], 7)
        self.assertEqual(result["blocked_cross_workspace_writes"], 1)
        self.assertEqual(result["blocked_unscoped_writes"], 1)


if __name__ == "__main__":
    unittest.main()
