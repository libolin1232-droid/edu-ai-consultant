import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.security import hash_password
from app.db.base import Base
from app.models.user import User, UserRole, UserStatus
from app.services.production_bootstrap_service import create_initial_admin
from app.services.production_launch_readiness_service import (
    evaluate_production_launch_readiness,
    inspect_production_launch_readiness,
)


def safe_production_settings(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "app_debug": False,
        "secret_key": "a-secure-production-secret-key-with-32-characters",
        "database_url": "postgresql+psycopg://app:secret@db.example/edu_ai",
        "feishu_notification_mode": "preview",
        "ai_model_provider": "disabled",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def initial_admin(**overrides) -> User:
    values = {
        "name": "正式管理员",
        "mobile": "13912345678",
        "role": UserRole.ADMIN,
        "status": UserStatus.ACTIVE,
        "password_hash": hash_password("StrongPassword2026"),
    }
    values.update(overrides)
    return User(**values)


class ProductionLaunchReadinessTestCase(unittest.TestCase):
    def test_database_inspection_counts_all_tables_and_bootstrap_audit(self) -> None:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        db = session_factory()
        try:
            create_initial_admin(
                db,
                name="正式管理员",
                mobile="13912345678",
                password="StrongPassword2026",
            )
            result = inspect_production_launch_readiness(
                db,
                config=safe_production_settings(),
            )
        finally:
            db.close()
            Base.metadata.drop_all(engine)
            engine.dispose()

        checks = {check.code: check.status for check in result.checks}
        self.assertFalse(result.ready)
        self.assertEqual(checks["postgresql_database"], "blocking")
        self.assertEqual(checks["initial_admin"], "ok")
        self.assertEqual(checks["schema_complete"], "ok")
        self.assertEqual(checks["business_data_empty"], "ok")
        self.assertEqual(checks["bootstrap_audit"], "ok")

    def test_clean_database_with_one_formal_admin_is_ready(self) -> None:
        table_counts = {
            "users": 1,
            "operation_audit_logs": 1,
            "customers": 0,
            "customer_followups": 0,
            "customer_appointments": 0,
            "knowledge_items": 0,
            "notification_deliveries": 0,
        }
        result = evaluate_production_launch_readiness(
            config=safe_production_settings(),
            dialect_name="postgresql",
            users=[initial_admin()],
            table_counts=table_counts,
            audit_actions=["system.bootstrap_admin"],
        )
        self.assertTrue(result.ready)
        self.assertTrue(all(check.status == "ok" for check in result.checks))

    def test_residual_business_data_and_demo_account_block_launch(self) -> None:
        table_counts = {
            "users": 2,
            "operation_audit_logs": 2,
            "customers": 3,
            "knowledge_items": 1,
            "notification_deliveries": 0,
        }
        result = evaluate_production_launch_readiness(
            config=safe_production_settings(),
            dialect_name="postgresql",
            users=[
                initial_admin(),
                initial_admin(
                    name="演示咨询师",
                    mobile="13800000000",
                    role=UserRole.CONSULTANT,
                    feishu_open_id="ou_demo_consultant",
                ),
            ],
            table_counts=table_counts,
            audit_actions=["system.bootstrap_admin", "customer.create"],
        )
        self.assertFalse(result.ready)
        blocking_codes = {
            check.code
            for check in result.checks
            if check.status == "blocking"
        }
        self.assertTrue(
            {
                "initial_admin",
                "demo_accounts",
                "business_data_empty",
                "bootstrap_audit",
            }.issubset(blocking_codes)
        )

    def test_unsafe_config_sqlite_or_missing_table_blocks_launch(self) -> None:
        result = evaluate_production_launch_readiness(
            config=safe_production_settings(
                app_debug=True,
                secret_key="change-me",
                database_url="sqlite:///./local.db",
            ),
            dialect_name="sqlite",
            users=[initial_admin()],
            table_counts={
                "users": 1,
                "operation_audit_logs": 1,
                "customers": None,
            },
            audit_actions=["system.bootstrap_admin"],
        )
        self.assertFalse(result.ready)
        blocking_codes = {
            check.code
            for check in result.checks
            if check.status == "blocking"
        }
        self.assertTrue(
            {
                "runtime_configuration",
                "postgresql_database",
                "schema_complete",
            }.issubset(blocking_codes)
        )


if __name__ == "__main__":
    unittest.main()
