import unittest

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.security import verify_password
from app.db.base import Base
from app.models.system import OperationAuditLog
from app.models.user import User, UserRole, UserStatus
from app.services.demo_data_guard import ensure_demo_data_allowed
from app.services.production_bootstrap_service import create_initial_admin


class ProductionBootstrapTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def tearDown(self) -> None:
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_empty_database_can_create_one_audited_initial_admin(self) -> None:
        db = self.session_factory()
        admin = create_initial_admin(
            db,
            name="正式管理员",
            mobile="13912345678",
            password="StrongPassword2026",
        )
        self.assertEqual(admin.role, UserRole.ADMIN)
        self.assertEqual(admin.status, UserStatus.ACTIVE)
        self.assertTrue(verify_password("StrongPassword2026", admin.password_hash))
        audit = db.scalar(
            select(OperationAuditLog).where(
                OperationAuditLog.action == "system.bootstrap_admin"
            )
        )
        self.assertIsNotNone(audit)
        self.assertEqual(audit.actor_id, admin.user_id)
        db.close()

    def test_existing_user_or_demo_credentials_block_bootstrap(self) -> None:
        db = self.session_factory()
        with self.assertRaises(ValueError):
            create_initial_admin(
                db,
                name="正式管理员",
                mobile="13800000003",
                password="StrongPassword2026",
            )
        with self.assertRaises(ValueError):
            create_initial_admin(
                db,
                name="正式管理员",
                mobile="13912345678",
                password="admin123456",
            )
        create_initial_admin(
            db,
            name="首位管理员",
            mobile="13912345678",
            password="StrongPassword2026",
        )
        with self.assertRaises(RuntimeError):
            create_initial_admin(
                db,
                name="第二位管理员",
                mobile="13987654321",
                password="AnotherPassword2026",
            )
        self.assertEqual(db.scalar(select(func.count()).select_from(User)), 1)
        db.close()

    def test_production_environment_blocks_demo_seed_data(self) -> None:
        original_env = settings.app_env
        try:
            settings.app_env = "production"
            with self.assertRaises(RuntimeError):
                ensure_demo_data_allowed()
            settings.app_env = "development"
            ensure_demo_data_allowed()
        finally:
            settings.app_env = original_env


if __name__ == "__main__":
    unittest.main()
