import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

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
from app.models.calendar_sync import FeishuAppointmentSync, FeishuCalendarSyncStatus
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.user import User, UserRole, UserStatus
from app.schemas.appointment import AppointmentCreate, AppointmentUpdate
from app.services.appointment_service import create_appointment, update_appointment
from app.services.customer_service import transfer_customer_owner
from app.services.feishu_calendar_service import (
    FeishuCalendarError,
    process_calendar_syncs,
)
from tests.support import create_team_workspace


class RecordingCalendarClient:
    def __init__(self) -> None:
        self.created_calendars = []
        self.created_events = []
        self.updated_events = []
        self.deleted_events = []
        self.added_attendees = []
        self.event_sequence = 0

    def create_shared_calendar(self, summary: str) -> str:
        self.created_calendars.append(summary)
        return "calendar_test"

    def create_event(self, calendar_id: str, event: dict, *, idempotency_key: str) -> str:
        self.event_sequence += 1
        event_id = f"event_{self.event_sequence}"
        self.created_events.append((calendar_id, event_id, event, idempotency_key))
        return event_id

    def update_event(self, calendar_id: str, event_id: str, event: dict) -> None:
        self.updated_events.append((calendar_id, event_id, event))

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        self.deleted_events.append((calendar_id, event_id))

    def add_user_attendee(self, calendar_id: str, event_id: str, open_id: str) -> dict:
        self.added_attendees.append((calendar_id, event_id, open_id))
        return {
            "type": "user",
            "user_id": open_id,
            "attendee_id": "attendee_test",
        }


class FailingCalendarClient(RecordingCalendarClient):
    def create_shared_calendar(self, summary: str) -> str:
        raise FeishuCalendarError("calendar permission denied")


class FeishuCalendarSyncTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_calendar_mode = settings.feishu_calendar_mode
        self.original_app_id = settings.feishu_app_id
        self.original_app_secret = settings.feishu_app_secret
        self.original_duration = settings.feishu_appointment_duration_minutes
        settings.feishu_calendar_mode = "disabled"
        settings.feishu_app_id = None
        settings.feishu_app_secret = None
        settings.feishu_appointment_duration_minutes = 60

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
            name="Calendar Manager",
            mobile="13830000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
            feishu_open_id="ou_real_manager",
        )
        self.consultant = User(
            name="Calendar Consultant",
            mobile="13830000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
            feishu_open_id="ou_real_consultant",
        )
        workspace = create_team_workspace(
            db,
            members=[
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
            ],
            owner=self.manager,
            supervisor=self.manager,
        )
        self.workspace_id = workspace.workspace_id
        db.commit()
        db.refresh(self.manager)
        db.refresh(self.consultant)
        self.manager_id = self.manager.user_id
        self.consultant_id = self.consultant.user_id

        set_session_workspace(db, self.workspace_id)
        self.customer = Customer(
            parent_name="敏感家长姓名",
            student_name="测试学生",
            student_grade="初二",
            intent_subject="数学",
            lead_source=LeadSource.AD_LEAD,
            phone="13930000000",
            current_school="敏感学校",
            campus_name="高新校区",
            current_stage=CustomerStage.INVITED_WAIT_VISIT,
            owner_id=self.consultant_id,
        )
        db.add(self.customer)
        db.commit()
        db.refresh(self.customer)
        self.customer_id = self.customer.customer_id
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
        settings.feishu_calendar_mode = self.original_calendar_mode
        settings.feishu_app_id = self.original_app_id
        settings.feishu_app_secret = self.original_app_secret
        settings.feishu_appointment_duration_minutes = self.original_duration

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": mobile, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def create_formal_appointment(self) -> CustomerAppointment:
        db = self.session_factory()
        try:
            set_session_workspace(db, self.workspace_id)
            return create_appointment(
                db,
                AppointmentCreate(
                    customer_id=self.customer_id,
                    appointment_type=AppointmentType.VISIT,
                    scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
                self.consultant_id,
            )
        finally:
            db.close()

    def test_formal_appointment_is_queued_and_manager_controls_sync(self) -> None:
        appointment = self.create_formal_appointment()
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        sync = db.scalar(
            select(FeishuAppointmentSync).where(
                FeishuAppointmentSync.appointment_id == appointment.appointment_id
            )
        )
        self.assertIsNotNone(sync)
        self.assertEqual(sync.status, FeishuCalendarSyncStatus.PENDING)
        db.close()

        consultant_headers = self.headers("13830000000", "consultant-test")
        manager_headers = self.headers("13830000001", "manager-test")
        forbidden = self.client.get(
            "/api/v1/calendar-sync/config",
            headers=consultant_headers,
        )
        self.assertEqual(forbidden.status_code, 403)
        preview = self.client.post(
            "/api/v1/calendar-sync/run",
            headers=manager_headers,
            json={"confirm_live": False},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["total"], 1)
        self.assertEqual(preview.json()["pending"], 1)
        blocked_live = self.client.post(
            "/api/v1/calendar-sync/run",
            headers=manager_headers,
            json={"confirm_live": True},
        )
        self.assertEqual(blocked_live.status_code, 409)

    def test_create_reschedule_and_owner_transfer_keep_one_current_event(self) -> None:
        appointment = self.create_formal_appointment()
        settings.feishu_calendar_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        recording = RecordingCalendarClient()

        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        synced = process_calendar_syncs(
            db,
            confirm_live=True,
            client=recording,
        )
        self.assertEqual(synced[0].status, FeishuCalendarSyncStatus.SYNCED)
        self.assertEqual(len(recording.created_calendars), 1)
        self.assertEqual(len(recording.created_events), 1)
        event_payload = recording.created_events[0][2]
        self.assertIn("测试学生", event_payload["summary"])
        self.assertIn("数学", event_payload["description"])
        self.assertNotIn("敏感家长姓名", str(event_payload))
        self.assertNotIn("13930000000", str(event_payload))
        self.assertNotIn("敏感学校", str(event_payload))
        self.assertEqual(
            recording.added_attendees[-1],
            ("calendar_test", "event_1", "ou_real_consultant"),
        )
        self.assertTrue(
            recording.created_events[0][3].endswith("-ou_real_consultant")
        )

        appointment_row = db.get(CustomerAppointment, appointment.appointment_id)
        customer_row = db.get(Customer, self.customer_id)
        update_appointment(
            db,
            appointment_row,
            customer_row,
            AppointmentUpdate(
                status=AppointmentStatus.RESCHEDULED,
                rescheduled_to=appointment_row.scheduled_at + timedelta(hours=2),
            ),
            self.consultant_id,
        )
        process_calendar_syncs(db, confirm_live=True, client=recording)
        self.assertEqual(len(recording.created_events), 1)
        self.assertEqual(recording.updated_events[-1][1], "event_1")

        customer_row = db.get(Customer, self.customer_id)
        manager_row = db.get(User, self.manager_id)
        transfer_customer_owner(
            db,
            customer_row,
            manager_row,
            changed_by=self.manager_id,
            reason="测试交接",
        )
        process_calendar_syncs(db, confirm_live=True, client=recording)
        self.assertEqual(recording.deleted_events[-1], ("calendar_test", "event_1"))
        self.assertEqual(len(recording.created_events), 2)
        self.assertEqual(
            recording.added_attendees[-1],
            ("calendar_test", "event_2", "ou_real_manager"),
        )
        self.assertTrue(
            recording.created_events[1][3].endswith("-ou_real_manager")
        )
        sync = db.scalar(
            select(FeishuAppointmentSync).where(
                FeishuAppointmentSync.appointment_id == appointment.appointment_id
            )
        )
        self.assertEqual(sync.event_id, "event_2")
        self.assertEqual(sync.attendee_open_id, "ou_real_manager")
        db.close()

    def test_calendar_failure_does_not_remove_the_business_appointment(self) -> None:
        appointment = self.create_formal_appointment()
        settings.feishu_calendar_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        syncs = process_calendar_syncs(
            db,
            confirm_live=True,
            client=FailingCalendarClient(),
        )
        self.assertEqual(syncs[0].status, FeishuCalendarSyncStatus.FAILED)
        self.assertIn("permission denied", syncs[0].error_message)
        self.assertIsNotNone(db.get(CustomerAppointment, appointment.appointment_id))
        db.close()

    def test_targeted_run_does_not_process_other_pending_appointments(self) -> None:
        first = self.create_formal_appointment()
        second = self.create_formal_appointment()
        settings.feishu_calendar_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        recording = RecordingCalendarClient()
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        syncs = process_calendar_syncs(
            db,
            confirm_live=True,
            appointment_ids=[second.appointment_id],
            client=recording,
        )
        self.assertEqual([item.appointment_id for item in syncs], [second.appointment_id])
        first_sync = db.scalar(
            select(FeishuAppointmentSync).where(
                FeishuAppointmentSync.appointment_id == first.appointment_id
            )
        )
        self.assertEqual(first_sync.status, FeishuCalendarSyncStatus.PENDING)
        self.assertEqual(len(recording.created_events), 1)
        db.close()

    def test_real_client_uses_user_id_and_confirms_attendee_response(self) -> None:
        from app.services.feishu_calendar_service import FeishuCalendarClient

        client = FeishuCalendarClient()
        with patch.object(
            client,
            "_request",
            return_value={
                "data": {
                    "attendees": [
                        {
                            "type": "user",
                            "user_id": "ou_real_consultant",
                            "attendee_id": "attendee_1",
                        }
                    ]
                }
            },
        ) as request:
            attendee = client.add_user_attendee(
                "calendar_test",
                "event_test",
                "ou_real_consultant",
            )

        request_payload = request.call_args.kwargs["json"]
        self.assertEqual(
            request_payload["attendees"],
            [{"type": "user", "user_id": "ou_real_consultant"}],
        )
        self.assertNotIn("attendee_id", request_payload["attendees"][0])
        self.assertEqual(attendee["attendee_id"], "attendee_1")

    def test_real_client_rejects_empty_attendee_success_response(self) -> None:
        from app.services.feishu_calendar_service import FeishuCalendarClient

        client = FeishuCalendarClient()
        with patch.object(
            client,
            "_request",
            return_value={"data": {"attendees": []}},
        ):
            with self.assertRaisesRegex(
                FeishuCalendarError,
                "飞书未确认日程参与人已添加",
            ):
                client.add_user_attendee(
                    "calendar_test",
                    "event_test",
                    "ou_real_consultant",
                )


if __name__ == "__main__":
    unittest.main()
