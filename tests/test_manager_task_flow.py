import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.customer import Customer, LeadSource
from app.models.user import User, UserRole, UserStatus
from tests.support import create_team_workspace


class ManagerTaskFlowTestCase(unittest.TestCase):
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
            name="Test Manager",
            mobile="13810000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.consultant = User(
            name="Test Consultant",
            mobile="13810000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        create_team_workspace(
            db,
            members=[
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
            ],
            owner=self.manager,
            supervisor=self.manager,
        )
        db.commit()
        db.refresh(self.manager)
        db.refresh(self.consultant)

        self.customer = Customer(
            parent_name="Test Parent",
            student_name="Test Student",
            student_grade="Grade 8",
            intent_subject="Math",
            lead_source=LeadSource.AD_LEAD,
            phone="13910000000",
            owner_id=self.consultant.user_id,
        )
        db.add(self.customer)
        db.commit()
        db.refresh(self.customer)
        self.customer.created_at = datetime.now(timezone.utc) - timedelta(days=5)
        db.commit()

        self.manager_id = str(self.manager.user_id)
        self.consultant_id = str(self.consultant.user_id)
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

    def auth_headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": mobile, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def manager_headers(self) -> dict[str, str]:
        return self.auth_headers("13810000001", "manager-test")

    def consultant_headers(self) -> dict[str, str]:
        return self.auth_headers("13810000000", "consultant-test")

    def create_manual_task(self, due_at: datetime) -> dict:
        response = self.client.post(
            "/api/v1/tasks/manual",
            headers=self.manager_headers(),
            json={
                "title": "Review priority customer",
                "description": "Confirm the parent request and next action.",
                "priority": "high",
                "due_at": due_at.isoformat(),
                "assigned_to": self.consultant_id,
                "customer_id": self.customer_id,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_manager_assignment_feedback_and_ledger_flow(self) -> None:
        task = self.create_manual_task(datetime.now(timezone.utc) + timedelta(hours=2))
        task_id = f"manual-{task['task_id']}"
        self.assertTrue(task["due_at"].endswith(("Z", "+00:00")), task["due_at"])
        consultant_headers = self.consultant_headers()

        task_center = self.client.get("/api/v1/tasks", headers=consultant_headers)
        self.assertEqual(task_center.status_code, 200, task_center.text)
        visible_task_ids = {item["task_id"] for item in task_center.json()["items"]}
        self.assertIn(task_id, visible_task_ids)

        empty_feedback = self.client.post(
            f"/api/v1/tasks/{task_id}/resolve",
            headers=consultant_headers,
            json={"status": "resolved", "notes": ""},
        )
        self.assertEqual(empty_feedback.status_code, 422, empty_feedback.text)

        feedback = "Parent contacted; next visit confirmed for tomorrow."
        completed = self.client.post(
            f"/api/v1/tasks/{task_id}/resolve",
            headers=consultant_headers,
            json={"status": "resolved", "notes": feedback},
        )
        self.assertEqual(completed.status_code, 200, completed.text)

        ledger = self.client.get(
            "/api/v1/tasks/manual?status=resolved",
            headers=self.manager_headers(),
        )
        self.assertEqual(ledger.status_code, 200, ledger.text)
        body = ledger.json()
        self.assertEqual(body["resolved"], 1)
        self.assertEqual(body["items"][0]["notes"], feedback)
        self.assertEqual(body["items"][0]["assignee_name"], "Test Consultant")
        self.assertEqual(body["items"][0]["customer_id"], self.customer_id)
        self.assertTrue(body["items"][0]["due_at"].endswith(("Z", "+00:00")), body["items"][0]["due_at"])
        self.assertTrue(
            body["items"][0]["completed_at"].endswith(("Z", "+00:00")),
            body["items"][0]["completed_at"],
        )

        task_center_after = self.client.get("/api/v1/tasks", headers=consultant_headers)
        remaining_ids = {item["task_id"] for item in task_center_after.json()["items"]}
        self.assertNotIn(task_id, remaining_ids)

    def test_management_permissions_and_capability_signals(self) -> None:
        self.create_manual_task(datetime.now(timezone.utc) - timedelta(hours=2))
        manager_headers = self.manager_headers()
        consultant_headers = self.consultant_headers()

        ledger = self.client.get("/api/v1/tasks/manual", headers=manager_headers)
        self.assertEqual(ledger.status_code, 200, ledger.text)
        self.assertEqual(ledger.json()["overdue"], 1)

        capability = self.client.get(
            "/api/v1/dashboard/capability-issues",
            headers=manager_headers,
        )
        self.assertEqual(capability.status_code, 200, capability.text)
        categories = {item["category"] for item in capability.json()["items"]}
        self.assertIn("followup_discipline", categories)
        self.assertIn("task_execution", categories)

        protected_paths = [
            "/api/v1/tasks/manual",
            "/api/v1/dashboard/capability-issues",
        ]
        for path in protected_paths:
            with self.subTest(path=path):
                response = self.client.get(path, headers=consultant_headers)
                self.assertEqual(response.status_code, 403, response.text)

    def test_manager_page_contract_contains_feedback_controls(self) -> None:
        manager_page = self.client.get("/manager-dashboard")
        manager_script = self.client.get("/static/manager_dashboard.js")
        task_script = self.client.get("/static/task_center.js")

        self.assertEqual(manager_page.status_code, 200)
        self.assertEqual(manager_script.status_code, 200)
        self.assertEqual(task_script.status_code, 200)

        html = manager_page.content.decode("utf-8")
        manager_js = manager_script.content.decode("utf-8")
        task_js = task_script.content.decode("utf-8")
        self.assertIn('id="manualTaskStatusFilter"', html)
        self.assertIn('id="capabilityIssueList"', html)
        self.assertIn("/api/v1/tasks/manual?limit=200", manager_js)
        self.assertIn("/api/v1/dashboard/capability-issues", manager_js)
        self.assertIn("当前成交/流失", html)
        self.assertIn("当前成交 / 当前流失", manager_js)
        self.assertIn('taskType === "appointment_recovery"', task_js)
        self.assertIn("提交任务执行结果", task_js)
        self.assertIn('manual_task: "主管任务"', task_js)
        self.assertNotIn('manual_task: "杂项任务"', task_js)
        self.assertNotIn("window.prompt", task_js)

    def test_manager_can_view_but_cannot_complete_consultant_customer_task(self) -> None:
        manager_headers = self.manager_headers()
        task_center = self.client.get("/api/v1/tasks", headers=manager_headers)
        self.assertEqual(task_center.status_code, 200, task_center.text)
        customer_task = next(
            item
            for item in task_center.json()["items"]
            if item.get("customer_id") == self.customer_id
            and item["task_type"] != "manual_task"
        )
        blocked = self.client.post(
            f"/api/v1/tasks/{customer_task['task_id']}/resolve",
            headers=manager_headers,
            json={"status": "resolved", "notes": "主管代为完成"},
        )
        self.assertEqual(blocked.status_code, 404, blocked.text)


if __name__ == "__main__":
    unittest.main()
