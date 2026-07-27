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
from app.services.dashboard_service import get_appointment_recovery_tracking
from tests.support import create_team_workspace


class ConversionJourneyTestCase(unittest.TestCase):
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
            name="Journey Consultant",
            mobile="13860000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("journey-test"),
        )
        create_team_workspace(
            db,
            members=[(consultant, UserRole.CONSULTANT)],
            owner=consultant,
        )
        db.commit()
        db.refresh(consultant)
        customer = Customer(
            parent_name="Journey Parent",
            student_name="Journey Student",
            student_grade="初二",
            intent_subject="数学",
            target_course_type="group_class",
            lead_source=LeadSource.AD_LEAD,
            phone="13960000000",
            current_stage=CustomerStage.FIRST_CONTACT,
            owner_id=consultant.user_id,
        )
        db.add(customer)
        db.commit()
        db.refresh(customer)
        self.customer_id = str(customer.customer_id)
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
            json={"mobile": "13860000000", "password": "journey-test"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def create_followup(self, stage: str, next_at: datetime) -> dict:
        response = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": datetime.now(timezone.utc).isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "invalid_reason": None,
                "stage_at_followup": stage,
                "surface_feedback": "家长同意继续推进。",
                "primary_objection": "need_consideration",
                "communication_summary": "已确认本次推进安排。",
                "next_action": "按约定完成下一步",
                "next_followup_at": next_at.isoformat(),
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def customer_tasks(self) -> list[dict]:
        response = self.client.get("/api/v1/tasks", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return [item for item in response.json()["items"] if item.get("customer_id") == self.customer_id]

    def customer_stage(self) -> str:
        response = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["current_stage"]

    def appointments(self) -> list[dict]:
        response = self.client.get(
            f"/api/v1/appointments?customer_id={self.customer_id}",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_direct_trial_stage_creates_trial_appointment(self) -> None:
        next_at = datetime.now(timezone.utc) + timedelta(days=1)
        self.create_followup("contacted_wait_trial", next_at)

        appointments = self.appointments()
        self.assertEqual(len(appointments), 1)
        self.assertEqual(appointments[0]["appointment_type"], "trial")
        self.assertEqual(self.customer_stage(), "contacted_wait_trial")
        self.assertEqual(self.customer_tasks(), [])

    def test_arrival_and_trial_completion_keep_separate_history_entries(self) -> None:
        next_at = datetime.now(timezone.utc) + timedelta(days=1)
        self.create_followup("contacted_wait_trial", next_at)
        appointment = self.appointments()[0]
        appointment_url = f"/api/v1/appointments/{appointment['appointment_id']}"

        arrived = self.client.patch(
            appointment_url,
            headers=self.headers,
            json={"status": "arrived", "result_notes": "家长和学生已经到校"},
        )
        self.assertEqual(arrived.status_code, 200, arrived.text)
        completed = self.client.patch(
            appointment_url,
            headers=self.headers,
            json={"status": "completed", "result_notes": "试听完成并记录反馈"},
        )
        self.assertEqual(completed.status_code, 200, completed.text)

        history = self.client.get(f"{appointment_url}/history", headers=self.headers)
        self.assertEqual(history.status_code, 200, history.text)
        transitions = [
            (item["from_status"], item["to_status"])
            for item in reversed(history.json())
            if item["from_status"] != item["to_status"]
        ]
        self.assertEqual(transitions, [("scheduled", "arrived"), ("arrived", "completed")])

    def test_visit_trial_plan_and_quote_progress_without_duplicate_tasks_or_regression(self) -> None:
        now = datetime.now(timezone.utc)
        self.create_followup("invited_wait_visit", now + timedelta(hours=2))
        visit = next(item for item in self.appointments() if item["appointment_type"] == "visit")
        self.assertEqual(self.customer_tasks(), [])

        arrived = self.client.patch(
            f"/api/v1/appointments/{visit['appointment_id']}",
            headers=self.headers,
            json={"status": "arrived", "result_notes": "家长和学生已到访"},
        )
        self.assertEqual(arrived.status_code, 200, arrived.text)
        self.assertEqual(self.customer_stage(), "visited_wait_trial")
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["schedule_trial"])

        self.create_followup("visited_wait_trial", now + timedelta(days=1))
        trial = next(item for item in self.appointments() if item["appointment_type"] == "trial")
        self.assertEqual(self.customer_tasks(), [])

        completed = self.client.patch(
            f"/api/v1/appointments/{trial['appointment_id']}",
            headers=self.headers,
            json={"status": "completed", "result_notes": "试听完成，等待方案"},
        )
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(self.customer_stage(), "trial_wait_plan")
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["plan_after_trial"])

        self.create_followup("quoted_wait_close", now - timedelta(days=1))
        self.assertEqual(self.customer_stage(), "quoted_wait_close")
        close_task = self.customer_tasks()[0]
        self.assertEqual(close_task["task_type"], "close_quote")
        blocked_close = self.client.post(
            f"/api/v1/tasks/{close_task['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "口头说已处理"},
        )
        self.assertEqual(blocked_close.status_code, 422, blocked_close.text)
        self.assertIn("登记成交、流失或暂缓结果", blocked_close.text)
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["close_quote"])

        old_visit_update = self.client.patch(
            f"/api/v1/appointments/{visit['appointment_id']}",
            headers=self.headers,
            json={"status": "completed", "result_notes": "补录旧到访结果"},
        )
        self.assertEqual(old_visit_update.status_code, 200, old_visit_update.text)
        self.assertEqual(self.customer_stage(), "quoted_wait_close")

        won = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={"status": "won", "course_name": "初二数学班课", "deal_amount": 9800},
        )
        self.assertEqual(won.status_code, 200, won.text)
        self.assertEqual(self.customer_stage(), "won")
        close_resolution = self.client.post(
            f"/api/v1/tasks/{close_task['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "正式成交结果已登记"},
        )
        self.assertEqual(close_resolution.status_code, 200, close_resolution.text)
        maintenance_tasks = self.customer_tasks()
        self.assertEqual([item["task_type"] for item in maintenance_tasks], ["weekly_maintenance"])
        self.assertEqual(maintenance_tasks[0]["title"], "成交客户首次维护")
        self.assertFalse(maintenance_tasks[0]["is_overdue"])

        invalid = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": datetime.now(timezone.utc).isoformat(),
                "channel": "phone",
                "is_valid_contact": False,
                "invalid_reason": "not_answered",
                "stage_at_followup": "won",
                "surface_feedback": "成交后首次维护电话未接通",
                "primary_objection": "insufficient_information",
                "next_action": "稍后再次联系",
                "next_followup_at": (now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid.status_code, 201, invalid.text)
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["weekly_maintenance"])

        self.create_followup("won", now + timedelta(days=7))
        self.assertEqual(self.customer_tasks(), [])

    def test_lost_outcome_closes_tasks_and_keeps_data_quality_consistent(self) -> None:
        lost = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={
                "status": "lost",
                "loss_reason": "家长选择其他机构",
                "can_reactivate": True,
            },
        )
        self.assertEqual(lost.status_code, 200, lost.text)
        self.assertEqual(self.customer_stage(), "lost")
        self.assertEqual(self.customer_tasks(), [])

        quality = self.client.get("/api/v1/dashboard/data-quality", headers=self.headers)
        self.assertEqual(quality.status_code, 200, quality.text)
        customer_issues = [
            item
            for item in quality.json()["issues"]
            if item["customer_id"] == self.customer_id
            and item["issue_type"] in {"missing_outcome", "outcome_stage_mismatch"}
        ]
        self.assertEqual(customer_issues, [])

        overview = self.client.get("/api/v1/dashboard/overview", headers=self.headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["weekly_review"]["lost_count"], 1)
        self.assertEqual(
            overview.json()["weekly_review"]["loss_reason_distribution"][0]["label"],
            "家长选择其他机构",
        )
        self.assertEqual(overview.json()["weekly_review"]["overdue_followup_count"], 0)

        invalid_reopen = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": datetime.now(timezone.utc).isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "invalid_reason": None,
                "stage_at_followup": "first_contact",
                "surface_feedback": "家长重新咨询",
                "primary_objection": "need_consideration",
                "communication_summary": "尝试通过普通跟进重新打开流失客户",
                "next_action": "先核对正式结果",
                "next_followup_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid_reopen.status_code, 422, invalid_reopen.text)
        self.assertEqual(self.customer_stage(), "lost")

        corrected = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={
                "status": "won",
                "course_name": "初二数学班课",
                "deal_amount": 9800,
                "loss_reason": "不应保留的旧流失原因",
                "can_reactivate": True,
                "pause_until": "2026-08-01",
            },
        )
        self.assertEqual(corrected.status_code, 200, corrected.text)
        self.assertIsNone(corrected.json()["loss_reason"])
        self.assertIsNone(corrected.json()["can_reactivate"])
        self.assertIsNone(corrected.json()["pause_until"])
        self.assertEqual(self.customer_stage(), "won")
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["weekly_maintenance"])

        corrected_overview = self.client.get("/api/v1/dashboard/overview", headers=self.headers)
        self.assertEqual(corrected_overview.status_code, 200, corrected_overview.text)
        self.assertEqual(corrected_overview.json()["weekly_review"]["lost_count"], 0)
        self.assertEqual(corrected_overview.json()["weekly_review"]["loss_reason_distribution"], [])

    def test_lost_customer_reactivation_keeps_history_and_requires_new_valid_followup(self) -> None:
        lost = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={
                "status": "lost",
                "loss_reason": "暂时选择其他机构",
                "can_reactivate": False,
            },
        )
        self.assertEqual(lost.status_code, 200, lost.text)

        blocked = self.client.post(
            f"/api/v1/customers/{self.customer_id}/reactivate",
            headers=self.headers,
            json={"to_stage": "first_contact", "reason": "家长重新咨询"},
        )
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertEqual(self.customer_stage(), "lost")

        eligible = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={
                "status": "lost",
                "loss_reason": "暂时选择其他机构",
                "can_reactivate": True,
            },
        )
        self.assertEqual(eligible.status_code, 200, eligible.text)
        reactivated = self.client.post(
            f"/api/v1/customers/{self.customer_id}/reactivate",
            headers=self.headers,
            json={"to_stage": "first_contact", "reason": "家长重新咨询暑期课程"},
        )
        self.assertEqual(reactivated.status_code, 200, reactivated.text)
        self.assertEqual(reactivated.json()["current_stage"], "first_contact")

        current_outcome = self.client.get(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
        )
        self.assertEqual(current_outcome.status_code, 200, current_outcome.text)
        self.assertIsNone(current_outcome.json())
        history = self.client.get(
            f"/api/v1/customers/{self.customer_id}/outcome-history",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()), 1)
        self.assertEqual(history.json()[0]["status"], "lost")
        self.assertEqual(history.json()[0]["loss_reason"], "暂时选择其他机构")
        self.assertEqual(history.json()[0]["reactivated_to_stage"], "first_contact")

        tasks = self.customer_tasks()
        self.assertEqual([item["task_type"] for item in tasks], ["lost_reactivation"])
        direct_resolve = self.client.post(
            f"/api/v1/tasks/{tasks[0]['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "直接标记完成"},
        )
        self.assertEqual(direct_resolve.status_code, 422, direct_resolve.text)
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["lost_reactivation"])

        now = datetime.now(timezone.utc)
        invalid = self.client.post(
            "/api/v1/followups",
            headers=self.headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": now.isoformat(),
                "channel": "phone",
                "is_valid_contact": False,
                "invalid_reason": "not_answered",
                "stage_at_followup": "first_contact",
                "surface_feedback": "重新激活后首次电话未接通",
                "primary_objection": "insufficient_information",
                "next_action": "次日再次联系",
                "next_followup_at": (now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid.status_code, 201, invalid.text)
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["lost_reactivation"])

        self.create_followup("contacted_wait_invite", now + timedelta(days=1))
        self.assertEqual(self.customer_stage(), "contacted_wait_invite")
        self.assertNotIn("lost_reactivation", {item["task_type"] for item in self.customer_tasks()})
        completed_after_evidence = self.client.post(
            f"/api/v1/tasks/{tasks[0]['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "有效跟进已保存"},
        )
        self.assertEqual(completed_after_evidence.status_code, 200, completed_after_evidence.text)
        self.assertEqual(completed_after_evidence.json()["task_type"], "lost_reactivation")

        overview = self.client.get("/api/v1/dashboard/overview", headers=self.headers)
        self.assertEqual(overview.status_code, 200, overview.text)
        self.assertEqual(overview.json()["weekly_review"]["lost_count"], 1)
        self.assertEqual(
            overview.json()["weekly_review"]["loss_reason_distribution"][0]["label"],
            "暂时选择其他机构",
        )

    def test_formal_appointment_and_no_show_create_only_one_correct_task(self) -> None:
        now = datetime.now(timezone.utc)
        self.create_followup("invited_wait_visit", now - timedelta(hours=2))
        visit = next(item for item in self.appointments() if item["appointment_type"] == "visit")
        self.assertEqual(self.customer_tasks(), [])

        no_show = self.client.patch(
            f"/api/v1/appointments/{visit['appointment_id']}",
            headers=self.headers,
            json={"status": "no_show", "result_notes": "家长临时未到"},
        )
        self.assertEqual(no_show.status_code, 200, no_show.text)
        tasks = self.customer_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["task_type"], "appointment_recovery")
        self.assertNotIn("overdue_followup", {item["task_type"] for item in tasks})

    def test_repeated_reschedule_keeps_history_and_creates_a_new_recovery_task(self) -> None:
        now = datetime.now(timezone.utc)
        original_time = now - timedelta(hours=2)
        self.create_followup("invited_wait_visit", original_time)
        visit = next(item for item in self.appointments() if item["appointment_type"] == "visit")
        appointment_id = visit["appointment_id"]

        no_show = self.client.patch(
            f"/api/v1/appointments/{appointment_id}",
            headers=self.headers,
            json={"status": "no_show", "result_notes": "Parent did not arrive."},
        )
        self.assertEqual(no_show.status_code, 200, no_show.text)
        first_task = next(item for item in self.customer_tasks() if item["task_type"] == "appointment_recovery")
        self.assertIn(f"appointment-recovery-{appointment_id}-no_show-", first_task["task_id"])

        first_resolved = self.client.post(
            f"/api/v1/tasks/{first_task['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "Reason confirmed; arrange another visit."},
        )
        self.assertEqual(first_resolved.status_code, 200, first_resolved.text)
        with self.session_factory() as db:
            first_tracking = get_appointment_recovery_tracking(db)
        self.assertEqual(first_tracking["pending"], 0)
        self.assertEqual(first_tracking["resolved"], 1)
        self.assertEqual(first_tracking["items"][0]["task_id"], first_task["task_id"])
        self.assertEqual(
            first_tracking["items"][0]["notes"],
            "Reason confirmed; arrange another visit.",
        )

        first_new_time = now + timedelta(days=1)
        first_reschedule = self.client.patch(
            f"/api/v1/appointments/{appointment_id}",
            headers=self.headers,
            json={
                "status": "rescheduled",
                "rescheduled_to": first_new_time.isoformat(),
                "result_notes": "First new visit time confirmed.",
            },
        )
        self.assertEqual(first_reschedule.status_code, 200, first_reschedule.text)
        second_task = next(item for item in self.customer_tasks() if item["task_type"] == "appointment_recovery")
        self.assertNotEqual(second_task["task_id"], first_task["task_id"])
        self.assertIn(f"appointment-recovery-{appointment_id}-rescheduled-", second_task["task_id"])
        with self.session_factory() as db:
            second_pending_tracking = get_appointment_recovery_tracking(db)
        self.assertEqual(second_pending_tracking["pending"], 1)
        self.assertEqual(second_pending_tracking["resolved"], 0)
        self.assertEqual(second_pending_tracking["items"][0]["task_id"], second_task["task_id"])

        second_resolved = self.client.post(
            f"/api/v1/tasks/{second_task['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "First reschedule handled."},
        )
        self.assertEqual(second_resolved.status_code, 200, second_resolved.text)
        with self.session_factory() as db:
            second_resolved_tracking = get_appointment_recovery_tracking(db)
        self.assertEqual(second_resolved_tracking["pending"], 0)
        self.assertEqual(second_resolved_tracking["resolved"], 1)
        self.assertEqual(second_resolved_tracking["items"][0]["task_id"], second_task["task_id"])

        second_new_time = now + timedelta(days=3)
        second_reschedule = self.client.patch(
            f"/api/v1/appointments/{appointment_id}",
            headers=self.headers,
            json={
                "status": "rescheduled",
                "rescheduled_to": second_new_time.isoformat(),
                "result_notes": "Second new visit time confirmed.",
            },
        )
        self.assertEqual(second_reschedule.status_code, 200, second_reschedule.text)
        third_task = next(item for item in self.customer_tasks() if item["task_type"] == "appointment_recovery")
        self.assertNotEqual(third_task["task_id"], second_task["task_id"])

        history = self.client.get(
            f"/api/v1/appointments/{appointment_id}/history",
            headers=self.headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        changes = history.json()
        self.assertEqual(len(changes), 3)
        self.assertEqual(changes[0]["change_type"], "rescheduled")
        self.assertEqual(changes[0]["from_status"], "rescheduled")
        self.assertEqual(changes[0]["to_status"], "rescheduled")
        self.assertEqual(changes[1]["from_status"], "no_show")
        self.assertEqual(changes[1]["to_status"], "rescheduled")
        self.assertEqual(changes[2]["from_status"], "scheduled")
        self.assertEqual(changes[2]["to_status"], "no_show")

    def test_resolved_trial_recovery_reveals_schedule_trial_task(self) -> None:
        now = datetime.now(timezone.utc)
        self.create_followup("visited_wait_trial", now + timedelta(hours=2))
        trial = next(item for item in self.appointments() if item["appointment_type"] == "trial")

        no_show = self.client.patch(
            f"/api/v1/appointments/{trial['appointment_id']}",
            headers=self.headers,
            json={"status": "no_show", "result_notes": "学生临时请假"},
        )
        self.assertEqual(no_show.status_code, 200, no_show.text)
        tasks = self.customer_tasks()
        self.assertEqual([item["task_type"] for item in tasks], ["appointment_recovery"])

        resolved = self.client.post(
            f"/api/v1/tasks/{tasks[0]['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "已确认原因，等待重新安排"},
        )
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual([item["task_type"] for item in self.customer_tasks()], ["schedule_trial"])


if __name__ == "__main__":
    unittest.main()
