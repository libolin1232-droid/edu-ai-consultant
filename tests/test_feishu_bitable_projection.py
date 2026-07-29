import json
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
from app.db.workspace_scope import set_session_workspace
from app.main import app
from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.followup import CustomerFollowup, FollowupChannel, PrimaryObjection
from app.models.user import User, UserRole, UserStatus
from tests.support import create_team_workspace


class FeishuBitableProjectionTestCase(unittest.TestCase):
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
        manager = User(
            name="投影主管",
            mobile="13831000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        consultant = User(
            name="投影咨询师",
            mobile="13831000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        workspace = create_team_workspace(
            db,
            members=[
                (manager, UserRole.CONSULTANT_MANAGER),
                (consultant, UserRole.CONSULTANT),
            ],
            name="投影机构 A",
            owner=manager,
            supervisor=manager,
        )
        self.workspace_id = workspace.workspace_id
        db.commit()
        db.refresh(manager)
        db.refresh(consultant)

        customer = Customer(
            parent_name="敏感家长甲",
            student_name="敏感学生甲",
            student_grade="初二",
            intent_subject="数学",
            lead_source=LeadSource.AD_LEAD,
            phone="13931000000",
            wechat_id="private-wechat",
            current_school="敏感学校",
            current_score_level="敏感成绩",
            current_learning_status="敏感学习原文",
            campus_name="高新校区",
            current_stage=CustomerStage.INVITED_WAIT_VISIT,
            owner_id=consultant.user_id,
        )
        db.add(customer)
        db.flush()
        now = datetime.now(timezone.utc)
        db.add(
            CustomerFollowup(
                customer_id=customer.customer_id,
                consultant_id=consultant.user_id,
                followup_time=now - timedelta(hours=2),
                channel=FollowupChannel.PHONE,
                is_valid_contact=True,
                stage_at_followup=CustomerStage.INVITED_WAIT_VISIT,
                surface_feedback="敏感沟通原文",
                primary_objection=PrimaryObjection.PRICE_HIGH,
                guessed_real_reason="敏感抗拒点",
                next_action="联系敏感家长甲确认",
                next_followup_at=now + timedelta(hours=2),
            )
        )
        db.add(
            CustomerAppointment(
                customer_id=customer.customer_id,
                consultant_id=consultant.user_id,
                appointment_type=AppointmentType.VISIT,
                scheduled_at=now + timedelta(days=1),
                status=AppointmentStatus.SCHEDULED,
                result_notes="敏感邀约备注",
            )
        )
        db.commit()
        db.close()

        db = self.session_factory()
        other_manager = User(
            name="机构 B 主管",
            mobile="13832000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("other-manager-test"),
        )
        other_workspace = create_team_workspace(
            db,
            members=[(other_manager, UserRole.CONSULTANT_MANAGER)],
            name="投影机构 B",
            owner=other_manager,
        )
        set_session_workspace(db, other_workspace.workspace_id)
        db.add(
            Customer(
                parent_name="机构 B 家长",
                student_name="机构 B 学生",
                student_grade="高三",
                intent_subject="机构B机密科目",
                lead_source=LeadSource.OTHER,
                phone="13932000000",
                current_stage=CustomerStage.NEW_LEAD,
                owner_id=other_manager.user_id,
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

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": mobile, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_manager_preview_contains_three_masked_read_only_tables(self) -> None:
        response = self.client.get(
            "/api/v1/bitable-sync/preview",
            headers=self.headers("13831000001", "manager-test"),
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["source_of_truth"], "system_database")
        self.assertFalse(payload["writeback_enabled"])
        self.assertEqual(payload["visibility_scope"], "manager_only_masked")
        self.assertEqual(
            {table["key"] for table in payload["tables"]},
            {"customer_progress", "formal_appointments", "task_risks"},
        )
        customer_table = next(
            table for table in payload["tables"] if table["key"] == "customer_progress"
        )
        self.assertEqual(len(customer_table["records"]), 1)
        self.assertTrue(customer_table["records"][0]["客户代号"].startswith("KH-"))
        self.assertEqual(customer_table["records"][0]["当前阶段"], "待到访")

    def test_preview_excludes_customer_identity_and_free_text(self) -> None:
        response = self.client.get(
            "/api/v1/bitable-sync/preview",
            headers=self.headers("13831000001", "manager-test"),
        )
        body = json.dumps(response.json(), ensure_ascii=False)
        for sensitive_value in [
            "敏感家长甲",
            "敏感学生甲",
            "13931000000",
            "private-wechat",
            "敏感学校",
            "敏感成绩",
            "敏感学习原文",
            "敏感沟通原文",
            "敏感抗拒点",
            "敏感邀约备注",
            "联系敏感家长甲确认",
        ]:
            self.assertNotIn(sensitive_value, body)

    def test_consultant_is_forbidden_and_other_workspace_is_isolated(self) -> None:
        forbidden = self.client.get(
            "/api/v1/bitable-sync/preview",
            headers=self.headers("13831000000", "consultant-test"),
        )
        self.assertEqual(forbidden.status_code, 403)

        manager_response = self.client.get(
            "/api/v1/bitable-sync/preview",
            headers=self.headers("13831000001", "manager-test"),
        )
        body = json.dumps(manager_response.json(), ensure_ascii=False)
        self.assertNotIn("机构B机密科目", body)


if __name__ == "__main__":
    unittest.main()
