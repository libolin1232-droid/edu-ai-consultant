import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.db.base import Base
from app.main import create_application
from app.scripts.run_production import read_production_server_config


class HealthAndProductionServerTestCase(unittest.TestCase):
    def build_client(self, *, create_tables: bool) -> tuple[TestClient, object]:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        if create_tables:
            Base.metadata.create_all(engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        app = create_application()

        def override_get_db():
            db = session_factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        return TestClient(app), engine

    def test_liveness_and_database_readiness_are_separate(self) -> None:
        ready_client, ready_engine = self.build_client(create_tables=True)
        try:
            self.assertEqual(ready_client.get("/health").json(), {"status": "ok"})
            self.assertEqual(
                ready_client.get("/health/live").json(),
                {"status": "alive"},
            )
            ready_response = ready_client.get("/health/ready")
            self.assertEqual(ready_response.status_code, 200)
            self.assertEqual(ready_response.json()["status"], "ready")
            self.assertEqual(
                ready_response.json()["available_tables"],
                len(Base.metadata.tables),
            )
        finally:
            ready_client.close()
            Base.metadata.drop_all(ready_engine)
            ready_engine.dispose()

        unready_client, unready_engine = self.build_client(create_tables=False)
        try:
            self.assertEqual(unready_client.get("/health/live").status_code, 200)
            unready_response = unready_client.get("/health/ready")
            self.assertEqual(unready_response.status_code, 503)
            self.assertEqual(unready_response.json()["schema"], "incomplete")
            self.assertEqual(unready_response.json()["available_tables"], 0)
        finally:
            unready_client.close()
            unready_engine.dispose()

    def test_production_server_environment_is_bounded(self) -> None:
        config = read_production_server_config(
            {
                "PORT": "8080",
                "WEB_CONCURRENCY": "3",
                "FORWARDED_ALLOW_IPS": "10.0.0.0/8",
            }
        )
        self.assertEqual(config.host, "0.0.0.0")
        self.assertEqual(config.port, 8080)
        self.assertEqual(config.workers, 3)
        self.assertEqual(config.forwarded_allow_ips, "10.0.0.0/8")

        with self.assertRaisesRegex(RuntimeError, "PORT"):
            read_production_server_config({"PORT": "invalid"})
        with self.assertRaisesRegex(RuntimeError, "WEB_CONCURRENCY"):
            read_production_server_config({"WEB_CONCURRENCY": "100"})

    def test_container_contract_excludes_local_data_and_uses_readiness(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        dockerfile = (project_root / "Dockerfile").read_text(encoding="utf-8")
        dockerignore = (project_root / ".dockerignore").read_text(encoding="utf-8")
        compose = (
            project_root / "deploy" / "docker-compose.production.example.yml"
        ).read_text(encoding="utf-8")
        production_env = (
            project_root / "deploy" / "production.env.example"
        ).read_text(encoding="utf-8")

        self.assertIn("COPY app /app/app", dockerfile)
        self.assertNotIn("COPY . ", dockerfile)
        self.assertIn("USER appuser", dockerfile)
        self.assertIn("/health/ready", dockerfile)
        self.assertIn("os.environ.get('PORT', '8000')", dockerfile)
        self.assertIn(".env.*", dockerignore)
        self.assertIn("*.db", dockerignore)
        self.assertIn("backups", dockerignore)
        self.assertIn("read_only: true", compose)
        self.assertIn("no-new-privileges:true", compose)
        self.assertIn("APP_ENV=production", production_env)
        self.assertIn("AI_MODEL_PROVIDER=disabled", production_env)
        self.assertNotIn("change-me", production_env)


if __name__ == "__main__":
    unittest.main()
