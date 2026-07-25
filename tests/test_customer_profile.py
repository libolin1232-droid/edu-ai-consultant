import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.db.workspace_scope import set_session_workspace
from app.main import app
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.user import User, UserRole, UserStatus
from tests.support import create_team_workspace


class CustomerProfileTestCase(unittest.TestCase):
    def setUp(self) -> None:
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
        self.manager = User(
            name="Profile Manager",
            mobile="13840000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.owner = User(
            name="Profile Owner",
            mobile="13840000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("owner-test"),
        )
        self.other_consultant = User(
            name="Other Consultant",
            mobile="13840000002",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("other-test"),
        )
        workspace = create_team_workspace(
            db,
            members=[
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.owner, UserRole.CONSULTANT),
                (self.other_consultant, UserRole.CONSULTANT),
            ],
            owner=self.manager,
            supervisor=self.manager,
        )
        self.workspace_id = workspace.workspace_id
        db.commit()
        db.refresh(self.owner)

        self.customer = Customer(
            parent_name="Profile Parent",
            student_name=None,
            student_grade="Grade 8",
            intent_subject="Math",
            lead_source=LeadSource.AD_LEAD,
            phone="13940000000",
            current_stage=CustomerStage.CONTACTED_WAIT_INVITE,
            owner_id=self.owner.user_id,
        )
        db.add(self.customer)
        db.commit()
        db.refresh(self.customer)
        self.customer_id = str(self.customer.customer_id)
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

    def test_stage_rules_and_profile_update_clear_data_quality_issue(self) -> None:
        owner_headers = self.headers("13840000000", "owner-test")
        profile_url = f"/api/v1/customers/{self.customer_id}/profile-completeness"

        initial = self.client.get(profile_url, headers=owner_headers)
        self.assertEqual(initial.status_code, 200, initial.text)
        self.assertEqual(initial.json()["required_count"], 5)
        self.assertEqual(initial.json()["missing_count"], 5)
        self.assertEqual(initial.json()["profile_status"], "needs_attention")

        before = self.client.get("/api/v1/dashboard/data-quality", headers=owner_headers)
        self.assertEqual(before.status_code, 200, before.text)
        self.assertEqual(before.json()["summary"]["profile_quality_count"], 1)
        self.assertIn("missing_profile", {item["issue_type"] for item in before.json()["issues"]})

        updated = self.client.patch(
            f"/api/v1/customers/{self.customer_id}",
            headers=owner_headers,
            json={
                "student_name": "Profile Student",
                "current_school": "City Middle School",
                "current_score_level": "B",
                "current_learning_status": "Needs support with algebra foundations.",
                "target_course_type": "undecided",
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)

        completed = self.client.get(profile_url, headers=owner_headers)
        self.assertEqual(completed.json()["completion_rate"], 1.0)
        self.assertEqual(completed.json()["missing_count"], 0)
        after = self.client.get("/api/v1/dashboard/data-quality", headers=owner_headers)
        self.assertEqual(after.json()["summary"]["profile_quality_count"], 0)

    def test_appointment_stage_adds_campus_requirements_and_respects_permissions(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        customer = db.get(Customer, self.customer.customer_id)
        customer.current_stage = CustomerStage.INVITED_WAIT_VISIT
        customer.student_name = "Profile Student"
        customer.current_school = "City Middle School"
        customer.current_score_level = "B"
        customer.current_learning_status = "Needs support with algebra foundations."
        customer.target_course_type = "undecided"
        db.commit()
        db.close()

        owner_headers = self.headers("13840000000", "owner-test")
        profile_url = f"/api/v1/customers/{self.customer_id}/profile-completeness"
        response = self.client.get(profile_url, headers=owner_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["required_count"], 7)
        self.assertEqual(
            {item["field"] for item in response.json()["missing_fields"]},
            {"campus_name", "distance_km"},
        )

        other_headers = self.headers("13840000002", "other-test")
        self.assertEqual(self.client.get(profile_url, headers=other_headers).status_code, 403)
        manager_headers = self.headers("13840000001", "manager-test")
        self.assertEqual(self.client.get(profile_url, headers=manager_headers).status_code, 200)

        capability = self.client.get("/api/v1/dashboard/capability-issues", headers=manager_headers)
        self.assertEqual(capability.status_code, 200, capability.text)
        self.assertIn("customer_profile", {item["category"] for item in capability.json()["items"]})

    def test_customer_detail_page_contains_profile_workflow(self) -> None:
        page = self.client.get("/customer-detail")
        script = self.client.get("/static/customer_detail.js")
        dashboard_script = self.client.get("/static/dashboard.js")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(script.status_code, 200)

        html = page.content.decode("utf-8")
        javascript = script.content.decode("utf-8")
        dashboard_javascript = dashboard_script.content.decode("utf-8")
        self.assertIn('id="openProfileBtn"', html)
        self.assertIn('id="profileDialog"', html)
        self.assertIn('id="customerSearch"', html)
        self.assertIn('id="customerList"', html)
        self.assertIn('class="panel customer-profile-panel"', html)
        self.assertIn('/static/app_shared.js', html)
        self.assertIn('escapeHtml', javascript)
        self.assertIn("/profile-completeness", javascript)
        self.assertIn("renderCustomerNavigator", javascript)
        self.assertIn('requestedAction === "profile"', javascript)
        self.assertIn("action=profile", dashboard_javascript)


if __name__ == "__main__":
    unittest.main()
