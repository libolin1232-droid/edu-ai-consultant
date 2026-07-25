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
from app.models.user import User, UserRole, UserStatus
from tests.support import create_team_workspace


class RepresentativeBusinessAcceptanceTestCase(unittest.TestCase):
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
            name="模拟验收咨询师",
            mobile="13871000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("acceptance-test"),
        )
        manager = User(
            name="模拟验收主管",
            mobile="13871000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("acceptance-test"),
        )
        create_team_workspace(
            db,
            members=[
                (consultant, UserRole.CONSULTANT),
                (manager, UserRole.CONSULTANT_MANAGER),
            ],
            owner=manager,
            supervisor=manager,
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
        self.headers = self.login("13871000000")
        self.manager_headers = self.login("13871000001")
        self.now = datetime.now(timezone.utc)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def login(self, mobile: str) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": mobile, "password": "acceptance-test"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def create_customer(self, index: int, label: str, grade: str = "初二", subject: str = "数学") -> dict:
        response = self.client.post(
            "/api/v1/customers",
            headers=self.headers,
            json={
                "parent_name": f"模拟家长{label}",
                "student_name": f"模拟学生{label}",
                "student_grade": grade,
                "intent_subject": subject,
                "target_course_type": "group_class",
                "lead_source": "ad_lead",
                "phone": f"199710000{index:02d}",
                "campus_name": "模拟校区",
                "distance_km": 3.5,
                "current_school": "模拟中学",
                "current_score_level": "中等",
                "current_learning_status": "基础题稳定，综合题需要提升",
                "has_previous_tutoring": False,
                "is_learning_elsewhere": False,
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def followup(
        self,
        customer_id: str,
        stage: str,
        next_at: datetime,
        *,
        valid: bool = True,
        invalid_reason: str | None = None,
        summary: str = "已确认下一步安排",
    ) -> dict:
        response = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": customer_id,
                "followup_time": self.now.isoformat(),
                "channel": "phone",
                "is_valid_contact": valid,
                "invalid_reason": invalid_reason,
                "stage_at_followup": stage,
                "surface_feedback": summary,
                "primary_objection": "need_consideration" if valid else "insufficient_information",
                "communication_summary": summary if valid else None,
                "next_action": "按约定继续推进" if valid else "再次联系",
                "next_followup_at": next_at.isoformat(),
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def appointments(self, customer_id: str) -> list[dict]:
        response = self.client.get(
            f"/api/v1/appointments?customer_id={customer_id}",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def task_types(self, customer_id: str) -> list[str]:
        response = self.client.get("/api/v1/tasks", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return [
            item["task_type"]
            for item in response.json()["items"]
            if item.get("customer_id") == customer_id
        ]

    def update_appointment(self, appointment_id: str, payload: dict) -> dict:
        response = self.client.patch(
            f"/api/v1/appointments/{appointment_id}",
            headers=self.headers,
            json=payload,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save_outcome(self, customer_id: str, payload: dict) -> dict:
        response = self.client.put(
            f"/api/v1/customers/{customer_id}/outcome",
            headers=self.headers,
            json=payload,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_eight_representative_customers_remain_consistent_across_modules(self) -> None:
        won = self.create_customer(1, "成交")
        self.followup(won["customer_id"], "invited_wait_visit", self.now + timedelta(hours=2))
        visit = next(item for item in self.appointments(won["customer_id"]) if item["appointment_type"] == "visit")
        self.update_appointment(visit["appointment_id"], {"status": "arrived", "result_notes": "模拟到访"})
        self.followup(won["customer_id"], "visited_wait_trial", self.now + timedelta(days=1))
        trial = next(item for item in self.appointments(won["customer_id"]) if item["appointment_type"] == "trial")
        self.update_appointment(trial["appointment_id"], {"status": "completed", "result_notes": "模拟试听完成"})
        self.followup(won["customer_id"], "quoted_wait_close", self.now - timedelta(hours=1))
        self.save_outcome(
            won["customer_id"],
            {"status": "won", "course_name": "模拟初二数学班课", "deal_amount": 9800, "lesson_hours": 40},
        )
        self.assertEqual(self.task_types(won["customer_id"]), ["weekly_maintenance"])

        unreachable = self.create_customer(2, "未接通", "初一", "英语")
        self.followup(
            unreachable["customer_id"],
            "new_lead",
            self.now + timedelta(days=1),
            valid=False,
            invalid_reason="not_answered",
            summary="电话未接通",
        )
        current = self.client.get(f"/api/v1/customers/{unreachable['customer_id']}", headers=self.headers)
        self.assertEqual(current.json()["current_stage"], "new_lead")

        trial_case = self.create_customer(3, "试听", "高一", "物理")
        self.followup(trial_case["customer_id"], "invited_wait_visit", self.now + timedelta(hours=3))
        trial_visit = self.appointments(trial_case["customer_id"])[0]
        self.update_appointment(trial_visit["appointment_id"], {"status": "arrived", "result_notes": "模拟到访"})
        self.followup(trial_case["customer_id"], "visited_wait_trial", self.now + timedelta(days=2))
        trial_appt = next(item for item in self.appointments(trial_case["customer_id"]) if item["appointment_type"] == "trial")
        self.update_appointment(trial_appt["appointment_id"], {"status": "completed", "result_notes": "模拟试听完成"})
        self.assertEqual(self.task_types(trial_case["customer_id"]), ["plan_after_trial"])

        no_show = self.create_customer(4, "爽约", "六年级", "数学")
        self.followup(no_show["customer_id"], "invited_wait_visit", self.now + timedelta(hours=4))
        no_show_appt = self.appointments(no_show["customer_id"])[0]
        self.update_appointment(no_show_appt["appointment_id"], {"status": "no_show", "result_notes": "模拟爽约"})
        self.assertEqual(self.task_types(no_show["customer_id"]), ["appointment_recovery"])

        rescheduled = self.create_customer(5, "改期", "初三", "化学")
        self.followup(rescheduled["customer_id"], "invited_wait_visit", self.now + timedelta(days=1))
        rescheduled_appt = self.appointments(rescheduled["customer_id"])[0]
        for day in (2, 3):
            self.update_appointment(
                rescheduled_appt["appointment_id"],
                {
                    "status": "rescheduled",
                    "rescheduled_to": (self.now + timedelta(days=day)).isoformat(),
                    "result_notes": f"第{day - 1}次模拟改期",
                },
            )
        history = self.client.get(
            f"/api/v1/appointments/{rescheduled_appt['appointment_id']}/history",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()), 2)
        self.assertEqual(self.task_types(rescheduled["customer_id"]), ["appointment_recovery"])

        paused = self.create_customer(6, "暂缓", "高二", "数学")
        self.save_outcome(
            paused["customer_id"],
            {
                "status": "paused",
                "pause_until": (self.now - timedelta(days=1)).date().isoformat(),
                "notes": "模拟考试后恢复",
            },
        )
        self.assertEqual(self.task_types(paused["customer_id"]), ["pause_reactivation"])

        lost = self.create_customer(7, "流失重启", "初二", "英语")
        self.save_outcome(
            lost["customer_id"],
            {"status": "lost", "loss_reason": "模拟选择其他机构", "can_reactivate": True},
        )
        reactivated = self.client.post(
            f"/api/v1/customers/{lost['customer_id']}/reactivate",
            headers=self.headers,
            json={"to_stage": "first_contact", "reason": "模拟暑期重新咨询"},
        )
        self.assertEqual(reactivated.status_code, 200, reactivated.text)
        lost_history = self.client.get(
            f"/api/v1/customers/{lost['customer_id']}/outcome-history",
            headers=self.headers,
        )
        self.assertEqual(len(lost_history.json()), 1)
        self.assertEqual(self.task_types(lost["customer_id"]), ["lost_reactivation"])

        maintenance = self.create_customer(8, "成交维护", "五年级", "英语")
        self.save_outcome(
            maintenance["customer_id"],
            {"status": "won", "course_name": "模拟五年级英语班课", "deal_amount": 6800},
        )
        self.followup(
            maintenance["customer_id"],
            "won",
            self.now + timedelta(days=1),
            valid=False,
            invalid_reason="not_answered",
            summary="维护电话未接通",
        )
        self.assertEqual(self.task_types(maintenance["customer_id"]), ["weekly_maintenance"])

        for page in [
            "/demo",
            "/customer-pool",
            "/customer-detail",
            "/followup-workbench",
            "/followup-calendar",
            "/task-center",
            "/manager-dashboard",
        ]:
            self.assertEqual(self.client.get(page).status_code, 200, page)

        overview = self.client.get("/api/v1/dashboard/overview", headers=self.headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertIn("weekly_review", overview.json())
        manager_dashboard = self.client.get(
            "/api/v1/dashboard/manager",
            headers=self.manager_headers,
        )
        self.assertEqual(manager_dashboard.status_code, 200, manager_dashboard.text)
        self.assertEqual(manager_dashboard.json()["total_customers"], 8)
        self.assertEqual(len(manager_dashboard.json()["items"]), 1)


if __name__ == "__main__":
    unittest.main()
