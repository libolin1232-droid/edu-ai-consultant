import unittest
from pathlib import Path

from app.core.config import Settings
from app.services.single_server_deployment_service import (
    evaluate_single_server_deployment_environment,
)


def deployment_settings(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "app_debug": False,
        "secret_key": "A_url_safe_production_secret_2026_abcdefghijkl",
        "database_url": (
            "postgresql+psycopg://edu_ai_app:"
            "A_url_safe_database_password_2026@db:5432/edu_ai"
        ),
        "feishu_notification_mode": "preview",
        "feishu_calendar_mode": "disabled",
        "ai_model_provider": "disabled",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def deployment_environment(**overrides) -> dict[str, str]:
    values = {
        "POSTGRES_USER": "edu_ai_app",
        "POSTGRES_PASSWORD": "A_url_safe_database_password_2026",
        "POSTGRES_DB": "edu_ai",
    }
    values.update(overrides)
    return values


class SingleServerDeploymentTestCase(unittest.TestCase):
    def test_safe_single_server_environment_is_ready(self) -> None:
        result = evaluate_single_server_deployment_environment(
            config=deployment_settings(),
            environment=deployment_environment(),
        )
        self.assertTrue(result.ready)
        self.assertTrue(all(check.status == "ok" for check in result.checks))

    def test_placeholders_and_early_integrations_block_launch(self) -> None:
        result = evaluate_single_server_deployment_environment(
            config=deployment_settings(
                secret_key="replace-with-at-least-32-random-characters",
                ai_model_provider="external",
                ai_model_name="example-model",
                feishu_notification_mode="live",
                feishu_calendar_mode="live",
                feishu_app_id="cli_example",
                feishu_app_secret="secret",
            ),
            environment=deployment_environment(
                POSTGRES_PASSWORD="replace-with-a-password",
            ),
        )
        blocking_codes = {
            check.code
            for check in result.checks
            if check.status == "blocking"
        }
        self.assertTrue(
            {
                "runtime_configuration",
                "database_credentials",
                "database_connection_alignment",
                "ai_disabled",
                "feishu_preview",
                "feishu_calendar_disabled",
            }.issubset(blocking_codes)
        )

    def test_compose_keeps_database_private_and_backup_out_of_git(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        compose = (
            project_root / "deploy" / "docker-compose.single-server.example.yml"
        ).read_text(encoding="utf-8")
        environment_example = (
            project_root / "deploy" / "single-server.env.example"
        ).read_text(encoding="utf-8")
        gitignore = (project_root / ".gitignore").read_text(encoding="utf-8")
        backup_script = (
            project_root / "deploy" / "scripts" / "backup_single_server.sh"
        ).read_text(encoding="utf-8")

        db_section, web_section = compose.split("  web:", maxsplit=1)
        self.assertNotIn("ports:", db_section)
        self.assertIn('"127.0.0.1:8000:8000"', web_section)
        self.assertIn("postgres_data:/var/lib/postgresql/data", compose)
        self.assertIn("condition: service_healthy", compose)
        self.assertIn("AI_MODEL_PROVIDER=disabled", environment_example)
        self.assertIn("FEISHU_CALENDAR_MODE=disabled", environment_example)
        self.assertIn("deploy/single-server.env", gitignore)
        self.assertIn("pg_restore --list", backup_script)
        self.assertIn("sha256sum", backup_script)


if __name__ == "__main__":
    unittest.main()
