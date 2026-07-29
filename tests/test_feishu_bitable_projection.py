import json
import unittest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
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
from app.models.bitable_sync import (
    FeishuBitableBinding,
    FeishuBitableBindingStatus,
)
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.followup import CustomerFollowup, FollowupChannel, PrimaryObjection
from app.models.user import User, UserRole, UserStatus
from app.services.feishu_bitable_client import FeishuBitableError
from app.services.feishu_bitable_service import (
    build_bitable_projection,
    build_synthetic_bitable_projection,
    refresh_bitable_projection,
    setup_bitable_binding,
)
from tests.support import create_team_workspace


class RecordingBitableClient:
    def __init__(self) -> None:
        self.app_token = "app_test"
        self.table_sequence = 1
        self.field_sequence = 10
        self.record_sequence = 20
        self.shared_open_ids: list[str] = []
        self.tables = {
            "tbl_default": {
                "name": "数据表",
                "fields": [
                    {
                        "field_id": "fld_primary",
                        "field_name": "多行文本",
                        "type": 1,
                        "is_primary": True,
                    },
                    {
                        "field_id": "fld_select",
                        "field_name": "单选",
                        "type": 3,
                        "is_primary": False,
                    },
                    {
                        "field_id": "fld_date",
                        "field_name": "日期",
                        "type": 5,
                        "is_primary": False,
                    },
                    {
                        "field_id": "fld_attachment",
                        "field_name": "附件",
                        "type": 17,
                        "is_primary": False,
                    },
                ],
                "records": [
                    {"record_id": f"rec_blank_{index}", "fields": {}}
                    for index in range(10)
                ],
            }
        }

    def create_app(self, name: str) -> tuple[str, str]:
        return self.app_token, f"https://www.feishu.cn/base/{self.app_token}"

    def get_app(self, app_token: str) -> dict:
        if app_token != self.app_token:
            raise FeishuBitableError("unknown app")
        return {"name": "test"}

    def list_tables(self, app_token: str) -> list[dict]:
        return [
            {"table_id": table_id, "name": table["name"]}
            for table_id, table in self.tables.items()
        ]

    def create_table(self, app_token: str, name: str, primary_field: str) -> str:
        self.table_sequence += 1
        table_id = f"tbl_{self.table_sequence}"
        self.tables[table_id] = {
            "name": name,
            "fields": [
                {
                    "field_id": f"fld_primary_{self.table_sequence}",
                    "field_name": primary_field,
                    "type": 1,
                    "is_primary": True,
                }
            ],
            "records": [],
        }
        return table_id

    def update_table_name(self, app_token: str, table_id: str, name: str) -> None:
        self.tables[table_id]["name"] = name

    def list_fields(self, app_token: str, table_id: str) -> list[dict]:
        return list(self.tables[table_id]["fields"])

    def update_primary_field(
        self,
        app_token: str,
        table_id: str,
        field_id: str,
        field_name: str,
    ) -> None:
        field = next(
            item
            for item in self.tables[table_id]["fields"]
            if item["field_id"] == field_id
        )
        field["field_name"] = field_name
        field["type"] = 1

    def create_field(
        self,
        app_token: str,
        table_id: str,
        *,
        field_name: str,
        field_type: int,
        description: str,
    ) -> str:
        self.field_sequence += 1
        field_id = f"fld_{self.field_sequence}"
        self.tables[table_id]["fields"].append(
            {
                "field_id": field_id,
                "field_name": field_name,
                "type": field_type,
                "is_primary": False,
            }
        )
        return field_id

    def delete_field(self, app_token: str, table_id: str, field_id: str) -> None:
        self.tables[table_id]["fields"] = [
            item
            for item in self.tables[table_id]["fields"]
            if item["field_id"] != field_id
        ]

    def list_records(self, app_token: str, table_id: str) -> list[dict]:
        return list(self.tables[table_id]["records"])

    def batch_create_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
    ) -> None:
        for fields in records:
            self.record_sequence += 1
            self.tables[table_id]["records"].append(
                {
                    "record_id": f"rec_{self.record_sequence}",
                    "fields": fields,
                }
            )

    def batch_update_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
    ) -> None:
        by_id = {
            item["record_id"]: item
            for item in self.tables[table_id]["records"]
        }
        for update in records:
            by_id[update["record_id"]]["fields"] = update["fields"]

    def batch_delete_records(
        self,
        app_token: str,
        table_id: str,
        record_ids: list[str],
    ) -> None:
        deleting = set(record_ids)
        self.tables[table_id]["records"] = [
            item
            for item in self.tables[table_id]["records"]
            if item["record_id"] not in deleting
        ]

    def add_view_collaborator(self, app_token: str, open_id: str) -> None:
        self.shared_open_ids.append(open_id)


class FailingBitableClient(RecordingBitableClient):
    def batch_create_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
    ) -> None:
        raise FeishuBitableError("bitable unavailable")


class FeishuBitableProjectionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_bitable_mode = settings.feishu_bitable_mode
        self.original_app_id = settings.feishu_app_id
        self.original_app_secret = settings.feishu_app_secret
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
            feishu_open_id="ou_projection_manager",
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
        self.manager_id = manager.user_id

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
        settings.feishu_bitable_mode = self.original_bitable_mode
        settings.feishu_app_id = self.original_app_id
        settings.feishu_app_secret = self.original_app_secret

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

    def test_setup_and_repeated_synthetic_refresh_keep_three_unique_tables(self) -> None:
        settings.feishu_bitable_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        remote = RecordingBitableClient()
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.get(User, self.manager_id)
        template = build_bitable_projection(db, manager)

        binding = setup_bitable_binding(
            db,
            manager,
            template,
            confirm_live=True,
            existing_app_token=remote.app_token,
            client=remote,
        )
        self.assertEqual(binding.status, FeishuBitableBindingStatus.READY)
        self.assertEqual(len(remote.tables), 3)
        self.assertEqual(
            {table["name"] for table in remote.tables.values()},
            {"客户推进", "正式邀约", "待办风险"},
        )
        self.assertEqual(remote.shared_open_ids, ["ou_projection_manager"])
        customer_fields = {
            item["field_name"]
            for item in remote.tables[binding.customer_table_id]["fields"]
        }
        self.assertNotIn("单选", customer_fields)
        self.assertNotIn("日期", customer_fields)
        self.assertNotIn("附件", customer_fields)

        synthetic = build_synthetic_bitable_projection(template)
        _, first = refresh_bitable_projection(
            db,
            manager,
            synthetic,
            confirm_live=True,
            client=remote,
        )
        self.assertEqual(sum(item.created for item in first), 3)
        self.assertEqual(sum(item.deleted for item in first), 10)
        for table in remote.tables.values():
            self.assertEqual(len(table["records"]), 1)

        _, second = refresh_bitable_projection(
            db,
            manager,
            synthetic,
            confirm_live=True,
            client=remote,
        )
        self.assertEqual(sum(item.created for item in second), 0)
        self.assertEqual(sum(item.updated for item in second), 3)
        self.assertEqual(sum(item.deleted for item in second), 0)
        for table in remote.tables.values():
            self.assertEqual(len(table["records"]), 1)
        db.close()

    def test_remote_failure_is_recorded_without_removing_business_data(self) -> None:
        settings.feishu_bitable_mode = "live"
        settings.feishu_app_id = "cli_test"
        settings.feishu_app_secret = "secret_test"
        remote = FailingBitableClient()
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        manager = db.get(User, self.manager_id)
        template = build_bitable_projection(db, manager)
        binding = setup_bitable_binding(
            db,
            manager,
            template,
            confirm_live=True,
            client=remote,
        )
        with self.assertRaisesRegex(FeishuBitableError, "bitable unavailable"):
            refresh_bitable_projection(
                db,
                manager,
                build_synthetic_bitable_projection(template),
                confirm_live=True,
                client=remote,
            )
        db.expire_all()
        failed_binding = db.get(FeishuBitableBinding, binding.binding_id)
        self.assertEqual(failed_binding.status, FeishuBitableBindingStatus.FAILED)
        self.assertEqual(
            db.scalar(select(func.count()).select_from(Customer)),
            1,
        )
        db.close()

    def test_live_setup_requires_explicit_enabled_configuration(self) -> None:
        settings.feishu_bitable_mode = "disabled"
        response = self.client.post(
            "/api/v1/bitable-sync/setup",
            headers=self.headers("13831000001", "manager-test"),
            json={"confirm_live": True, "existing_app_token": "app_test"},
        )
        self.assertEqual(response.status_code, 409, response.text)

        forbidden = self.client.get(
            "/api/v1/bitable-sync/config",
            headers=self.headers("13831000000", "consultant-test"),
        )
        self.assertEqual(forbidden.status_code, 403)


if __name__ == "__main__":
    unittest.main()
