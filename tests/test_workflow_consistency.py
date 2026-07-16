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
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.user import User, UserRole, UserStatus


class WorkflowConsistencyTestCase(unittest.TestCase):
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
        consultant = User(
            name="Workflow Consultant",
            mobile="13850000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("workflow-test"),
        )
        db.add(consultant)
        db.commit()
        db.refresh(consultant)
        customer = Customer(
            parent_name="Workflow Parent",
            student_name="Workflow Student",
            student_grade="",
            intent_subject="",
            lead_source=LeadSource.AD_LEAD,
            phone="13950000000",
            owner_id=consultant.user_id,
        )
        db.add(customer)
        db.commit()
        db.refresh(customer)
        self.customer_id = str(customer.customer_id)
        self.consultant_id = consultant.user_id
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
        login = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13850000000", "password": "workflow-test"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def create_valid_followup(self, stage: str = "first_contact") -> dict:
        now = datetime.now(timezone.utc)
        response = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": now.isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "invalid_reason": None,
                "stage_at_followup": stage,
                "surface_feedback": "家长希望先了解学习方案。",
                "primary_objection": "need_consideration",
                "communication_summary": "已了解孩子情况，家长希望进一步评估。",
                "next_action": "下周再次沟通",
                "next_followup_at": (now + timedelta(days=7)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_profile_completion_regenerates_suggestion_without_duplicate_followup(self) -> None:
        followup = self.create_valid_followup()
        suggestion_url = f"/api/v1/ai/followups/{followup['followup_id']}/suggestions"

        blocked = self.client.post(suggestion_url, headers=self.headers)
        self.assertEqual(blocked.status_code, 422, blocked.text)

        updated = self.client.patch(
            f"/api/v1/customers/{self.customer_id}",
            headers=self.headers,
            json={
                "student_grade": "初二",
                "intent_subject": "数学",
                "target_course_type": "undecided",
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)

        first = self.client.post(suggestion_url, headers=self.headers)
        second = self.client.post(suggestion_url, headers=self.headers)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(first.json()["raw_json"]["customer_context"]["course_type"], "待评估班型")
        self.assertNotIn("一对一", first.json().get("recommended_script") or "")

        followups = self.client.get(
            f"/api/v1/followups?customer_id={self.customer_id}",
            headers=self.headers,
        )
        suggestions = self.client.get(suggestion_url, headers=self.headers)
        self.assertEqual(len(followups.json()), 1)
        self.assertEqual(len(suggestions.json()), 2)

    def test_resolved_daily_task_disappears_from_customer_priorities(self) -> None:
        tasks = self.client.get("/api/v1/tasks", headers=self.headers)
        self.assertEqual(tasks.status_code, 200, tasks.text)
        first_touch = next(item for item in tasks.json()["items"] if item["task_type"] == "first_touch")

        priorities = self.client.get("/api/v1/followups/today-priorities", headers=self.headers)
        self.assertIn(first_touch["task_id"], {item["task_id"] for item in priorities.json()})

        resolved = self.client.post(
            f"/api/v1/tasks/{first_touch['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "已完成首次联系"},
        )
        self.assertEqual(resolved.status_code, 200, resolved.text)
        after = self.client.get("/api/v1/followups/today-priorities", headers=self.headers)
        self.assertNotIn(first_touch["task_id"], {item["task_id"] for item in after.json()})

    def test_won_customer_gets_one_weekly_maintenance_task_until_followed_up(self) -> None:
        outcome = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={"status": "won", "course_name": "数学课程"},
        )
        self.assertEqual(outcome.status_code, 200, outcome.text)

        tasks = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        weekly = [item for item in tasks if item["task_type"] == "weekly_maintenance"]
        self.assertEqual(len(weekly), 1)
        self.assertEqual(weekly[0]["current_stage"], "won")

        self.create_valid_followup(stage="won")
        tasks_after = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        self.assertFalse(any(item["task_type"] == "weekly_maintenance" for item in tasks_after))
        customer = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=self.headers)
        self.assertEqual(customer.json()["current_stage"], "won")

    def test_page_contracts_expose_switching_editing_and_correct_calendar_actions(self) -> None:
        detail_html = self.client.get("/customer-detail").content.decode("utf-8")
        workbench_html = self.client.get("/followup-workbench").content.decode("utf-8")
        calendar_html = self.client.get("/followup-calendar").content.decode("utf-8")
        calendar_js = self.client.get("/static/followup_calendar.js").content.decode("utf-8")

        self.assertIn('id="customerList"', detail_html)
        self.assertIn('id="customerSearch"', detail_html)
        self.assertIn('id="profileCourseType"', detail_html)
        self.assertIn('id="customerSwitcher"', workbench_html)
        self.assertIn('id="editProfileLink"', workbench_html)
        self.assertIn('id="generateLatestSuggestionBtn"', workbench_html)
        self.assertIn('id="appointmentResultActions"', calendar_html)
        self.assertIn("邀约日历", calendar_html)
        self.assertIn("仅统计正式邀约", calendar_html)
        self.assertIn("state.appointments.map(normalizeAppointment)", calendar_js)
        self.assertNotIn('/api/v1/followups', calendar_js)
        self.assertNotIn('/api/v1/tasks', calendar_js)
        self.assertNotIn("normalizeFollowup", calendar_js)
        self.assertNotIn("normalizeManualTask", calendar_js)
        self.assertNotIn("这是旧跟进日程", calendar_js)


if __name__ == "__main__":
    unittest.main()
