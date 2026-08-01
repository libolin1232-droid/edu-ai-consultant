import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.config import settings
from app.core.security import decode_access_token, hash_password
from app.db.base_class import Base
from app.main import app
from app.models.user import User, UserRole, UserStatus
from app.services.feishu_auth_service import (
    FeishuAuthError,
    FeishuIdentity,
    exchange_feishu_authorization_code,
)
from tests.support import create_team_workspace


class FeishuOAuthTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_settings = {
            "feishu_app_id": settings.feishu_app_id,
            "feishu_app_secret": settings.feishu_app_secret,
            "feishu_oauth_redirect_uri": settings.feishu_oauth_redirect_uri,
            "feishu_direct_login_enabled": settings.feishu_direct_login_enabled,
            "app_env": settings.app_env,
        }
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        settings.feishu_oauth_redirect_uri = "http://127.0.0.1:8000/demo"
        settings.feishu_direct_login_enabled = False
        settings.app_env = "development"

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            future=True,
        )
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        self.active_user = User(
            name="飞书咨询师",
            mobile="13830000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("oauth-test"),
            feishu_open_id="ou_oauth_consultant",
            feishu_union_id="on_oauth_consultant",
        )
        self.inactive_user = User(
            name="已停用成员",
            mobile="13830000001",
            role=UserRole.CONSULTANT,
            status=UserStatus.INACTIVE,
            password_hash=hash_password("oauth-test"),
            feishu_open_id="ou_inactive_consultant",
        )
        self.orphan_user = User(
            name="飞书个人使用者",
            mobile="13830000002",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("oauth-test"),
            feishu_open_id="ou_oauth_orphan",
            feishu_union_id="on_oauth_orphan",
        )
        workspace = create_team_workspace(
            db,
            members=[
                (self.active_user, UserRole.CONSULTANT),
                (self.inactive_user, UserRole.CONSULTANT),
            ],
            owner=self.active_user,
        )
        self.workspace_id = workspace.workspace_id
        db.add(self.orphan_user)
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
        for name, value in self.original_settings.items():
            setattr(settings, name, value)

    def test_oauth_config_builds_current_authorization_url(self) -> None:
        response = self.client.get("/api/v1/auth/feishu/config")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["enabled"])
        query = parse_qs(urlparse(payload["authorize_url"]).query)
        self.assertEqual(query["client_id"], ["cli_test"])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["redirect_uri"], ["http://127.0.0.1:8000/demo"])
        self.assertNotIn("secret_test", response.text)

    @patch("app.api.v1.endpoints.auth.exchange_feishu_authorization_code")
    def test_authorization_code_logs_in_bound_active_member(self, exchange_mock) -> None:
        exchange_mock.return_value = FeishuIdentity(
            open_id="ou_oauth_consultant",
            union_id="on_oauth_consultant",
            name="飞书咨询师",
        )
        response = self.client.post(
            "/api/v1/auth/feishu/login",
            json={"code": "one-time-code"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        claims = decode_access_token(payload["access_token"])
        self.assertEqual(claims["workspace_id"], str(self.workspace_id))
        self.assertEqual(payload["user"]["name"], "飞书咨询师")
        exchange_mock.assert_called_once_with("one-time-code")

    @patch("app.api.v1.endpoints.auth.exchange_feishu_authorization_code")
    def test_unbound_or_inactive_feishu_identity_is_rejected(self, exchange_mock) -> None:
        exchange_mock.return_value = FeishuIdentity(open_id="ou_not_bound")
        unbound = self.client.post(
            "/api/v1/auth/feishu/login",
            json={"code": "unbound-code"},
        )
        self.assertEqual(unbound.status_code, 401, unbound.text)
        self.assertIn("尚未绑定", unbound.json()["detail"])

        exchange_mock.return_value = FeishuIdentity(open_id="ou_inactive_consultant")
        inactive = self.client.post(
            "/api/v1/auth/feishu/login",
            json={"code": "inactive-code"},
        )
        self.assertEqual(inactive.status_code, 403, inactive.text)
        self.assertIn("已停用", inactive.json()["detail"])

    @patch("app.api.v1.endpoints.auth.exchange_feishu_authorization_code")
    def test_first_feishu_login_creates_personal_workspace(self, exchange_mock) -> None:
        exchange_mock.return_value = FeishuIdentity(
            open_id="ou_oauth_orphan",
            union_id="on_oauth_orphan",
            name="飞书个人使用者",
        )
        response = self.client.post(
            "/api/v1/auth/feishu/login",
            json={"code": "orphan-code"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        user = response.json()["user"]
        self.assertEqual(user["workspace_type"], "personal")
        self.assertEqual(user["role"], "consultant")
        self.assertTrue(user["is_workspace_owner"])

    def test_direct_open_id_login_is_disabled_by_default(self) -> None:
        response = self.client.post(
            "/api/v1/auth/feishu/login",
            json={"open_id": "ou_oauth_consultant"},
        )
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("授权码", response.json()["detail"])

    def test_dashboard_contains_oauth_state_validation(self) -> None:
        html = self.client.get("/demo").content.decode("utf-8")
        javascript = self.client.get("/static/dashboard.js").content.decode("utf-8")
        self.assertIn('id="feishuLoginBtn"', html)
        self.assertIn("eduAiFeishuLoginState", javascript)
        self.assertIn("window.crypto.getRandomValues", javascript)
        self.assertIn("/api/v1/auth/feishu/login", javascript)
        self.assertIn("expectedState !== returnedState", javascript)


class FeishuOAuthClientTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_settings = {
            "feishu_app_id": settings.feishu_app_id,
            "feishu_app_secret": settings.feishu_app_secret,
            "feishu_oauth_redirect_uri": settings.feishu_oauth_redirect_uri,
            "feishu_api_base_url": settings.feishu_api_base_url,
        }
        settings.feishu_app_id = "cli_client_test"
        settings.feishu_app_secret = "client_secret_test"
        settings.feishu_oauth_redirect_uri = "http://127.0.0.1:8000/demo"
        settings.feishu_api_base_url = "https://open.feishu.test"

    def tearDown(self) -> None:
        for name, value in self.original_settings.items():
            setattr(settings, name, value)

    def test_code_exchange_keeps_provider_token_on_server(self) -> None:
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path.endswith("/oauth/token"):
                body = json.loads(request.content)
                self.assertEqual(body["client_secret"], "client_secret_test")
                self.assertEqual(body["code"], "single-use-code")
                return httpx.Response(
                    200,
                    json={"code": 0, "access_token": "u-sensitive-token"},
                )
            self.assertEqual(
                request.headers["Authorization"],
                "Bearer u-sensitive-token",
            )
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "open_id": "ou_client_test",
                        "union_id": "on_client_test",
                        "name": "测试成员",
                    },
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            identity = exchange_feishu_authorization_code(
                "single-use-code",
                client=client,
            )
        self.assertEqual(identity.open_id, "ou_client_test")
        self.assertEqual(identity.union_id, "on_client_test")
        self.assertEqual(len(requests), 2)

    def test_invalid_provider_code_returns_safe_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"code": 20003, "msg": "invalid code"})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaisesRegex(FeishuAuthError, "授权码无效"):
                exchange_feishu_authorization_code("used-code", client=client)


if __name__ == "__main__":
    unittest.main()
