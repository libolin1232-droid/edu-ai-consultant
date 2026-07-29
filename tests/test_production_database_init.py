import unittest

from sqlalchemy import create_mock_engine

from app.core.config import Settings
from app.db.base import Base
from app.services.production_database_service import validate_clean_production_target


def production_settings(**overrides) -> Settings:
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


class ProductionDatabaseInitTestCase(unittest.TestCase):
    def test_clean_target_requires_safe_production_postgresql_and_zero_tables(self) -> None:
        config = production_settings()
        validate_clean_production_target(
            config=config,
            dialect_name="postgresql",
            existing_tables=[],
        )

        with self.assertRaisesRegex(RuntimeError, "APP_ENV=production"):
            validate_clean_production_target(
                config=production_settings(app_env="development"),
                dialect_name="postgresql",
                existing_tables=[],
            )
        with self.assertRaisesRegex(RuntimeError, "只允许使用 PostgreSQL"):
            validate_clean_production_target(
                config=config,
                dialect_name="sqlite",
                existing_tables=[],
            )
        with self.assertRaisesRegex(RuntimeError, "已存在表"):
            validate_clean_production_target(
                config=config,
                dialect_name="postgresql",
                existing_tables=["users"],
            )
        with self.assertRaisesRegex(RuntimeError, "生产环境配置检查未通过"):
            validate_clean_production_target(
                config=production_settings(secret_key="change-me"),
                dialect_name="postgresql",
                existing_tables=[],
            )

    def test_all_current_models_compile_to_postgresql_ddl(self) -> None:
        statements: list[str] = []
        mock_engine = None

        def record(sql, *args, **kwargs) -> None:
            statements.append(str(sql.compile(dialect=mock_engine.dialect)))

        mock_engine = create_mock_engine(
            "postgresql+psycopg://",
            record,
        )
        Base.metadata.create_all(mock_engine)

        ddl = "\n".join(statements)
        self.assertEqual(len(Base.metadata.tables), 30)
        self.assertIn("CREATE TABLE users", ddl)
        self.assertIn("CREATE TABLE customers", ddl)
        self.assertIn("CREATE TABLE knowledge_item_versions", ddl)
        self.assertIn("CREATE TABLE workspace_member_handoffs", ddl)
        self.assertIn("CREATE TABLE workspace_member_handoff_items", ddl)


if __name__ == "__main__":
    unittest.main()
