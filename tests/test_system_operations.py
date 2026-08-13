import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.config import Settings
from app.core.request_context import install_request_context_middleware
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.customer import Customer, LeadSource
from app.models.system import SystemErrorLog
from app.models.user import User, UserRole, UserStatus
from app.services.system_service import collect_runtime_issues, validate_runtime_config
from tests.support import create_team_workspace


class SystemOperationsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        self.admin = User(
            name="System Admin",
            mobile="13860000003",
            role=UserRole.ADMIN,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("admin-test"),
        )
        self.manager = User(
            name="System Manager",
            mobile="13860000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.consultant = User(
            name="System Consultant",
            mobile="13860000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        create_team_workspace(
            db,
            members=[
                (self.admin, UserRole.ADMIN),
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
            ],
            owner=self.admin,
            supervisor=self.manager,
        )
        self.customer = Customer(
            parent_name="Audit Parent",
            student_name="Audit Student",
            student_grade="初二",
            intent_subject="数学",
            lead_source=LeadSource.AD_LEAD,
            phone="13960000000",
            owner_id=self.consultant.user_id,
        )
        db.add(self.customer)
        db.commit()
        self.customer_id = str(self.customer.customer_id)
        self.consultant_id = self.consultant.user_id
        self.manager_id = self.manager.user_id
        db.close()

        session_factory = self.session_factory

        def override_get_db():
            test_db = session_factory()
            try:
                yield test_db
            finally:
                test_db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"mobile": mobile, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_status_is_admin_only_and_never_exposes_secret_values(self) -> None:
        admin_headers = self.headers("13860000003", "admin-test")
        manager_headers = self.headers("13860000001", "manager-test")
        response = self.client.get("/api/v1/system/status", headers=admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(response.json()["overall_status"], {"ok", "warning", "error"})
        serialized = response.text.lower()
        self.assertNotIn("feishu_app_secret", serialized)
        self.assertNotIn("secret_key", serialized)
        self.assertEqual(self.client.get("/api/v1/system/status", headers=manager_headers).status_code, 403)

        supplied = dict(admin_headers)
        supplied["X-Request-ID"] = "acceptance-request-001"
        echoed = self.client.get("/api/v1/system/status", headers=supplied)
        self.assertEqual(echoed.headers["X-Request-ID"], "acceptance-request-001")

    def test_critical_business_operations_are_visible_in_audit_log(self) -> None:
        admin_headers = self.headers("13860000003", "admin-test")
        consultant_headers = self.headers("13860000000", "consultant-test")
        created = self.client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "name": "Audited Consultant",
                "mobile": "13860000010",
                "role": "consultant",
                "password": "audit-pass-123",
                "supervisor_user_id": str(self.manager_id),
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        outcome = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=consultant_headers,
            json={"status": "lost", "loss_reason": "家长暂不考虑", "can_reactivate": True},
        )
        self.assertEqual(outcome.status_code, 200, outcome.text)

        audit_response = self.client.get("/api/v1/system/audit-logs", headers=admin_headers)
        self.assertEqual(audit_response.status_code, 200, audit_response.text)
        audits = audit_response.json()
        actions = {item["action"] for item in audits}
        self.assertIn("user.create", actions)
        self.assertIn("customer.save_outcome", actions)
        self.assertTrue(all("password" not in str(item["details"]).lower() for item in audits))
        self.assertEqual(
            self.client.get("/api/v1/system/audit-logs", headers=consultant_headers).status_code,
            403,
        )

    def test_error_register_can_be_read_without_private_exception_text(self) -> None:
        db = self.session_factory()
        db.add(
            SystemErrorLog(
                request_id="request-for-test",
                method="POST",
                path="/api/v1/test",
                status_code=500,
                actor_id=self.consultant_id,
                error_type="RuntimeError",
                safe_message="系统处理请求时发生未处理异常。",
            )
        )
        db.commit()
        db.close()
        response = self.client.get(
            "/api/v1/system/errors",
            headers=self.headers("13860000003", "admin-test"),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()[0]["actor_name"], "System Consultant")
        self.assertNotIn("traceback", response.text.lower())

    def test_system_admin_page_exposes_safe_admin_workflow(self) -> None:
        response = self.client.get("/system-admin")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("系统管理", response.text)
        self.assertIn("/static/system_admin.js", response.text)

        script = self.client.get("/static/system_admin.js")
        self.assertEqual(script.status_code, 200, script.text)
        self.assertIn("/api/v1/system/status", script.text)
        self.assertIn("/api/v1/system/errors?limit=200", script.text)
        self.assertIn("/api/v1/system/audit-logs?limit=200", script.text)
        self.assertIn('currentUser.role !== "admin"', script.text)
        self.assertNotIn("FEISHU_APP_SECRET", script.text)

    def test_production_runtime_config_rejects_unsafe_defaults(self) -> None:
        unsafe = Settings(
            _env_file=None,
            app_env="production",
            app_debug=True,
            secret_key="change-me",
            database_url="sqlite:///./production.db",
            feishu_notification_mode="live",
            feishu_app_id=None,
            feishu_app_secret=None,
        )
        codes = {issue.code for issue in collect_runtime_issues(unsafe)}
        self.assertTrue({"default_secret", "debug_enabled", "sqlite_database"}.issubset(codes))
        with self.assertRaises(RuntimeError):
            validate_runtime_config(unsafe)

        safe = Settings(
            _env_file=None,
            app_env="production",
            app_debug=False,
            secret_key="a-secure-production-secret-that-is-long-enough",
            database_url="postgresql+psycopg://user:password@db.example/edu_ai",
            feishu_notification_mode="preview",
            ai_model_provider="disabled",
        )
        validate_runtime_config(safe)

        safe_moonshot = Settings(
            _env_file=None,
            app_env="production",
            app_debug=False,
            secret_key="a-secure-production-secret-that-is-long-enough",
            database_url="postgresql+psycopg://user:password@db.example/edu_ai",
            feishu_notification_mode="preview",
            ai_model_provider="moonshot",
            ai_model_name="kimi-k2.6",
            moonshot_api_key="test-key-not-a-real-secret",
        )
        validate_runtime_config(safe_moonshot)

        incomplete_moonshot = safe_moonshot.model_copy(
            update={"moonshot_api_key": None}
        )
        self.assertIn(
            "incomplete_ai_config",
            {issue.code for issue in collect_runtime_issues(incomplete_moonshot)},
        )
        invalid_ai_limits = safe_moonshot.model_copy(
            update={"ai_model_daily_request_limit": 0}
        )
        self.assertIn(
            "invalid_ai_usage_limits",
            {issue.code for issue in collect_runtime_issues(invalid_ai_limits)},
        )

        unsafe_prod_alias = Settings(
            _env_file=None,
            app_env="prod",
            app_debug=True,
            secret_key="change-me",
            database_url="sqlite:///./production.db",
        )
        with self.assertRaises(RuntimeError):
            validate_runtime_config(unsafe_prod_alias)

    def test_unhandled_error_returns_trackable_id_without_exception_text(self) -> None:
        isolated_app = FastAPI()
        install_request_context_middleware(isolated_app)

        @isolated_app.get("/fail")
        def fail_request():
            raise RuntimeError("private database connection detail")

        error_id = uuid4()
        with patch("app.core.request_context.record_system_error_safely", return_value=error_id) as recorder:
            with TestClient(isolated_app, raise_server_exceptions=False) as client:
                response = client.get("/fail")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error_id"], str(error_id))
        self.assertNotIn("private database", response.text.lower())
        self.assertTrue(response.headers["X-Request-ID"])
        self.assertEqual(recorder.call_args.kwargs["error_type"], "RuntimeError")


if __name__ == "__main__":
    unittest.main()
