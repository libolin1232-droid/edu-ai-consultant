import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.user import User, UserRole, UserStatus


class UserAdminTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        db.add_all(
            [
                User(
                    name="Test Admin",
                    mobile="13830000003",
                    role=UserRole.ADMIN,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("admin-test"),
                ),
                User(
                    name="Test Manager",
                    mobile="13830000001",
                    role=UserRole.CONSULTANT_MANAGER,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("manager-test"),
                ),
                User(
                    name="Existing Consultant",
                    mobile="13830000000",
                    role=UserRole.CONSULTANT,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("consultant-test"),
                ),
            ]
        )
        db.commit()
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

    def test_manager_creates_consultant_and_duplicate_binding_is_blocked(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        created = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "New Consultant",
                "mobile": "13830000010",
                "role": "consultant",
                "password": "new-pass-123",
                "feishu_open_id": "ou_real_new_consultant",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        created_user = created.json()
        self.assertEqual(created_user["role"], "consultant")

        login = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13830000010", "password": "new-pass-123"},
        )
        self.assertEqual(login.status_code, 200, login.text)

        duplicate = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "Duplicate Binding",
                "mobile": "13830000011",
                "role": "consultant",
                "password": "new-pass-456",
                "feishu_open_id": "ou_real_new_consultant",
            },
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

        forbidden_role = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "Unexpected Admin",
                "mobile": "13830000012",
                "role": "admin",
                "password": "new-pass-789",
            },
        )
        self.assertEqual(forbidden_role.status_code, 403, forbidden_role.text)

    def test_deactivation_invalidates_existing_token_and_self_deactivation_is_blocked(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        consultant = next(item for item in users if item["mobile"] == "13830000000")
        manager = next(item for item in users if item["mobile"] == "13830000001")

        deactivated = self.client.patch(
            f"/api/v1/users/{consultant['user_id']}",
            headers=manager_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)
        self.assertEqual(deactivated.json()["status"], "inactive")

        stale_token = self.client.get("/api/v1/users/me", headers=consultant_headers)
        self.assertEqual(stale_token.status_code, 403, stale_token.text)
        new_login = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13830000000", "password": "consultant-test"},
        )
        self.assertEqual(new_login.status_code, 403, new_login.text)

        self_deactivate = self.client.patch(
            f"/api/v1/users/{manager['user_id']}",
            headers=manager_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(self_deactivate.status_code, 422, self_deactivate.text)

    def test_password_reset_permissions_and_page_contract(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        consultant = next(item for item in users if item["mobile"] == "13830000000")

        reset = self.client.post(
            f"/api/v1/users/{consultant['user_id']}/reset-password",
            headers=manager_headers,
            json={"new_password": "reset-pass-123"},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(
            self.client.post(
                "/api/v1/auth/login",
                json={"mobile": "13830000000", "password": "reset-pass-123"},
            ).status_code,
            200,
        )

        forbidden_list = self.client.get("/api/v1/users", headers=consultant_headers)
        self.assertEqual(forbidden_list.status_code, 403, forbidden_list.text)

        page = self.client.get("/user-admin")
        script = self.client.get("/static/user_admin.js")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(script.status_code, 200)
        html = page.content.decode("utf-8")
        javascript = script.content.decode("utf-8")
        self.assertIn('id="createBtn"', html)
        self.assertIn('id="passwordDialog"', html)
        self.assertIn("/reset-password", javascript)
        self.assertIn("/api/v1/users", javascript)


if __name__ == "__main__":
    unittest.main()
