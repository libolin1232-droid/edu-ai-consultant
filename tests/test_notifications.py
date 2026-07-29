import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.config import settings
from app.core.security import hash_password
from app.db.base_class import Base
from app.db.workspace_scope import set_session_workspace
from app.main import app
from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.followup import CustomerFollowup, FollowupChannel, PrimaryObjection
from app.models.notification import NotificationDelivery, NotificationScene, NotificationStatus
from app.models.user import User, UserRole, UserStatus
from app.services.notification_service import (
    build_due_notification_candidates,
    build_notification_card,
    build_notification_candidates,
    candidate_to_dict,
    dispatch_notifications,
)
from tests.support import create_team_workspace


class NotificationFlowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_feishu_mode = settings.feishu_notification_mode
        self.original_feishu_app_id = settings.feishu_app_id
        self.original_feishu_app_secret = settings.feishu_app_secret
        self.original_public_base_url = settings.app_public_base_url
        self.original_oauth_redirect_uri = settings.feishu_oauth_redirect_uri
        settings.feishu_notification_mode = "preview"
        settings.feishu_app_id = None
        settings.feishu_app_secret = None
        settings.app_public_base_url = "https://edu-ai.example.com"
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        manager = User(
            name="Notification Manager",
            mobile="13820000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
            feishu_open_id="ou_real_manager",
        )
        consultant = User(
            name="Notification Consultant",
            mobile="13820000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
            feishu_open_id="ou_real_consultant",
        )
        workspace = create_team_workspace(
            db,
            members=[
                (manager, UserRole.CONSULTANT_MANAGER),
                (consultant, UserRole.CONSULTANT),
            ],
            owner=manager,
            supervisor=manager,
        )
        self.workspace_id = workspace.workspace_id
        db.commit()
        db.refresh(consultant)
        customer = Customer(
            parent_name="Reminder Parent",
            student_name="Reminder Student",
            student_grade="Grade 7",
            intent_subject="English",
            lead_source=LeadSource.AD_LEAD,
            phone="13920000000",
            current_stage=CustomerStage.CONTACTED_WAIT_INVITE,
            owner_id=consultant.user_id,
        )
        db.add(customer)
        db.commit()
        db.refresh(customer)
        now = datetime.now(timezone.utc)
        db.add(
            CustomerFollowup(
                customer_id=customer.customer_id,
                consultant_id=consultant.user_id,
                followup_time=now - timedelta(days=3),
                channel=FollowupChannel.PHONE,
                is_valid_contact=True,
                stage_at_followup=CustomerStage.CONTACTED_WAIT_INVITE,
                surface_feedback="Needs more details",
                primary_objection=PrimaryObjection.NEED_CONSIDERATION,
                next_action="Confirm schedule",
                next_followup_at=now - timedelta(days=1),
            )
        )
        db.add_all(
            [
                CustomerAppointment(
                    customer_id=customer.customer_id,
                    consultant_id=consultant.user_id,
                    appointment_type=AppointmentType.VISIT,
                    scheduled_at=now + timedelta(hours=2),
                    status=AppointmentStatus.SCHEDULED,
                ),
                CustomerAppointment(
                    customer_id=customer.customer_id,
                    consultant_id=consultant.user_id,
                    appointment_type=AppointmentType.TRIAL,
                    scheduled_at=now - timedelta(days=1),
                    status=AppointmentStatus.NO_SHOW,
                ),
            ]
        )
        overdue_customer = Customer(
            parent_name="Overdue Parent",
            student_name="Overdue Student",
            student_grade="Grade 8",
            intent_subject="Math",
            lead_source=LeadSource.AD_LEAD,
            phone="13920000001",
            current_stage=CustomerStage.CONTACTED_WAIT_INVITE,
            owner_id=consultant.user_id,
        )
        db.add(overdue_customer)
        db.flush()
        db.add(
            CustomerFollowup(
                customer_id=overdue_customer.customer_id,
                consultant_id=consultant.user_id,
                followup_time=now - timedelta(days=3),
                channel=FollowupChannel.PHONE,
                is_valid_contact=True,
                stage_at_followup=CustomerStage.CONTACTED_WAIT_INVITE,
                surface_feedback="Needs follow-up",
                primary_objection=PrimaryObjection.NEED_CONSIDERATION,
                next_action="Call again",
                next_followup_at=now - timedelta(days=1),
            )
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
        settings.feishu_notification_mode = self.original_feishu_mode
        settings.feishu_app_id = self.original_feishu_app_id
        settings.feishu_app_secret = self.original_feishu_app_secret
        settings.app_public_base_url = self.original_public_base_url
        settings.feishu_oauth_redirect_uri = self.original_oauth_redirect_uri

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"mobile": mobile, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def manager_headers(self) -> dict[str, str]:
        return self.headers("13820000001", "manager-test")

    def test_preview_uses_connected_business_data(self) -> None:
        response = self.client.post(
            "/api/v1/notifications/preview",
            headers=self.manager_headers(),
            json={"scenes": ["overdue_followup", "appointment_reminder", "appointment_recovery", "manager_daily_report"]},
        )
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()
        scenes = {item["scene"] for item in items}
        self.assertEqual(
            scenes,
            {"overdue_followup", "appointment_reminder", "appointment_recovery", "manager_daily_report"},
        )
        self.assertTrue(all(item["can_send"] for item in items))
        self.assertTrue(any("Reminder Parent" in item["content"] for item in items))
        self.assertTrue(all(item["message_type"] == "interactive" for item in items))
        self.assertTrue(
            all(
                item["action_url"].startswith("https://edu-ai.example.com/")
                for item in items
            )
        )

    def test_appointment_reminder_does_not_repeat_parent_suffix(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        customer = db.scalar(
            select(Customer).where(Customer.parent_name == "Reminder Parent")
        )
        manager = db.scalar(
            select(User).where(User.role == UserRole.CONSULTANT_MANAGER)
        )
        customer.parent_name = "测试学生家长"
        db.add(customer)
        db.commit()

        candidates = build_notification_candidates(
            db,
            manager,
            scenes=[NotificationScene.APPOINTMENT_REMINDER],
        )

        self.assertEqual(len(candidates), 1)
        self.assertIn("测试学生家长将在", candidates[0].content)
        self.assertNotIn("家长家长", candidates[0].content)
        db.close()

    def test_notification_card_contains_business_action_and_audit_hint(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.scalar(select(User).where(User.role == UserRole.CONSULTANT_MANAGER))
        self.assertIsNotNone(manager)
        candidate = build_notification_candidates(
            db,
            manager,
            scenes=[NotificationScene.OVERDUE_FOLLOWUP],
        )[0]
        card = build_notification_card(candidate)
        self.assertIsNotNone(card)
        self.assertEqual(card["header"]["title"]["content"], "逾期跟进提醒")
        button = card["elements"][1]["actions"][0]
        self.assertEqual(button["text"]["content"], "处理逾期任务")
        self.assertEqual(
            button["url"],
            "https://edu-ai.example.com/task-center?filter=overdue_followup",
        )
        self.assertIn("业务记录", card["elements"][2]["elements"][0]["content"])
        preview = candidate_to_dict(candidate)
        self.assertEqual(preview["message_type"], "interactive")
        db.close()

    def test_local_http_url_does_not_generate_a_broken_card_button(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.scalar(select(User).where(User.role == UserRole.CONSULTANT_MANAGER))
        self.assertIsNotNone(manager)
        candidate = build_notification_candidates(
            db,
            manager,
            scenes=[NotificationScene.OVERDUE_FOLLOWUP],
        )[0]
        settings.app_public_base_url = "http://127.0.0.1:8000"
        self.assertIsNone(build_notification_card(candidate))
        preview = candidate_to_dict(candidate)
        self.assertEqual(preview["message_type"], "text")
        self.assertIsNone(preview["action_url"])
        db.close()

    def test_notification_falls_back_to_text_without_public_url(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.scalar(select(User).where(User.role == UserRole.CONSULTANT_MANAGER))
        self.assertIsNotNone(manager)
        candidate = build_notification_candidates(
            db,
            manager,
            scenes=[NotificationScene.MANAGER_DAILY_REPORT],
        )[0]
        settings.app_public_base_url = None
        settings.feishu_oauth_redirect_uri = None
        self.assertIsNone(build_notification_card(candidate))
        preview = candidate_to_dict(candidate)
        self.assertEqual(preview["message_type"], "text")
        self.assertIsNone(preview["action_url"])
        db.close()

    def test_live_dispatch_prefers_interactive_card(self) -> None:
        class RecordingClient:
            def __init__(self) -> None:
                self.cards = []
                self.texts = []

            def send_interactive(self, open_id: str, card: dict) -> str:
                self.cards.append((open_id, card))
                return "om_card_message"

            def send_text(self, open_id: str, content: str) -> str:
                self.texts.append((open_id, content))
                return "om_text_message"

        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.scalar(select(User).where(User.role == UserRole.CONSULTANT_MANAGER))
        self.assertIsNotNone(manager)
        candidate = build_notification_candidates(
            db,
            manager,
            scenes=[NotificationScene.MANAGER_DAILY_REPORT],
        )[0]
        settings.feishu_notification_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        recording_client = RecordingClient()
        deliveries = dispatch_notifications(
            db,
            [candidate],
            confirm_live=True,
            client=recording_client,
        )
        self.assertEqual(deliveries[0].status, NotificationStatus.SENT)
        self.assertEqual(deliveries[0].response_message_id, "om_card_message")
        self.assertEqual(len(recording_client.cards), 1)
        self.assertFalse(recording_client.texts)
        db.close()

    def test_preview_history_permissions_and_live_guard(self) -> None:
        manager_headers = self.manager_headers()
        dispatch = self.client.post(
            "/api/v1/notifications/dispatch",
            headers=manager_headers,
            json={"scenes": ["manager_daily_report"], "confirm_live": False},
        )
        self.assertEqual(dispatch.status_code, 200, dispatch.text)
        self.assertGreaterEqual(dispatch.json()["previewed"], 1)

        history = self.client.get("/api/v1/notifications/deliveries", headers=manager_headers)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertGreaterEqual(len(history.json()), 1)

        live = self.client.post(
            "/api/v1/notifications/dispatch",
            headers=manager_headers,
            json={"scenes": ["manager_daily_report"], "confirm_live": True},
        )
        self.assertEqual(live.status_code, 409, live.text)

        consultant_headers = self.headers("13820000000", "consultant-test")
        forbidden = self.client.post(
            "/api/v1/notifications/preview",
            headers=consultant_headers,
            json={"scenes": ["overdue_followup"]},
        )
        self.assertEqual(forbidden.status_code, 403, forbidden.text)

    def test_notification_page_contract(self) -> None:
        page = self.client.get("/notification-center")
        script = self.client.get("/static/notification_center.js")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(script.status_code, 200)
        html = page.content.decode("utf-8")
        javascript = script.content.decode("utf-8")
        self.assertIn('id="sendLiveBtn"', html)
        self.assertIn('id="dispatchDetails"', html)
        self.assertIn("确认真实发送", html)
        self.assertIn('href="/task-center"', html)
        self.assertIn("/api/v1/notifications/preview", javascript)
        self.assertIn("/api/v1/notifications/dispatch", javascript)
        self.assertIn("scrollIntoView", javascript)
        self.assertIn("本次没有重复发送", javascript)
        self.assertIn("error_message", javascript)

    def test_due_scan_excludes_already_sent_and_unbound_messages(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.scalar(select(User).where(User.role == UserRole.CONSULTANT_MANAGER))
        self.assertIsNotNone(manager)
        now = datetime.now(timezone.utc)
        candidates = build_due_notification_candidates(db, manager, now=now)
        self.assertTrue(candidates)
        self.assertTrue(all(item.blocked_reason is None for item in candidates))

        target = candidates[0]
        db.add(
            NotificationDelivery(
                scene=target.scene,
                recipient_user_id=target.recipient.user_id,
                recipient_open_id=target.recipient.feishu_open_id,
                title=target.title,
                content=target.content,
                status=NotificationStatus.SENT,
                source_type=target.source_type,
                source_id=target.source_id,
                dedupe_key=target.dedupe_key,
                sent_at=now,
            )
        )
        db.commit()
        remaining = build_due_notification_candidates(db, manager, now=now)
        self.assertNotIn(target.dedupe_key, {item.dedupe_key for item in remaining})
        db.close()


if __name__ == "__main__":
    unittest.main()
