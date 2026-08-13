import json
import unittest
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import patch
from uuid import UUID

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.customer import Customer, CustomerStage, CustomerStageLog
from app.models.customer_import import CustomerImportBatch, CustomerImportBatchStatus
from app.models.system import OperationAuditLog
from app.models.user import User, UserRole, UserStatus
from app.services.ai_model_service import ModelGatewayResponse
from tests.support import create_team_workspace


class ImportMappingGateway:
    enabled = True
    provider = "test-moonshot"
    model_name = "test-kimi"

    def __init__(self) -> None:
        self.calls = []

    def generate_json(self, **kwargs):
        self.calls.append(kwargs)
        return ModelGatewayResponse(
            output={
                "table_structure": "one_customer_per_row",
                "structure_reason": "每列形态稳定，适合按行解析客户。",
                "mappings": [
                    {
                        "column_id": "C1",
                        "target_field": "student_name",
                        "confidence": 0.92,
                        "reason": "安全描述与形态更接近学生称呼列。",
                        "uncertain": False,
                    },
                    {
                        "column_id": "C2",
                        "target_field": "phone",
                        "confidence": 0.99,
                        "reason": "号码形态符合联系电话。",
                        "uncertain": False,
                    },
                ]
            },
            token_input=88,
            token_output=44,
        )


class TimeoutImportMappingGateway(ImportMappingGateway):
    def generate_json(self, **kwargs):
        self.calls.append(kwargs)
        raise TimeoutError


class CustomerImportTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        self.admin = User(
            name="Import Admin",
            mobile="13870000003",
            role=UserRole.ADMIN,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("admin-test"),
        )
        self.principal = User(
            name="Import Principal",
            mobile="13870000004",
            role=UserRole.PRINCIPAL,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("principal-test"),
        )
        self.manager = User(
            name="Import Manager",
            mobile="13870000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.consultant = User(
            name="Import Consultant",
            mobile="13870000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        self.other_consultant = User(
            name="Other Consultant",
            mobile="13870000002",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("other-test"),
        )
        create_team_workspace(
            db,
            members=[
                (self.admin, UserRole.ADMIN),
                (self.principal, UserRole.PRINCIPAL),
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
                (self.other_consultant, UserRole.CONSULTANT),
            ],
            owner=self.admin,
            supervisor=self.manager,
        )
        db.commit()
        self.consultant_id = self.consultant.user_id
        self.other_consultant_id = self.other_consultant.user_id
        self.manager_id = self.manager.user_id
        self.principal_id = self.principal.user_id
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

    @staticmethod
    def xlsx_file(headers: list[str], rows: list[list[str]]) -> bytes:
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
        stream = BytesIO()
        workbook.save(stream)
        return stream.getvalue()

    def test_template_preview_apply_duplicate_and_safe_revert_flow(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        template = self.client.get("/api/v1/customers/import/template?format=xlsx", headers=consultant_headers)
        self.assertEqual(template.status_code, 200, template.text)

        files = {
            "file": (
                "legacy-customers.xlsx",
                template.content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        preview = self.client.post("/api/v1/customers/import/preview", headers=consultant_headers, files=files)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["create_count"], 2)
        self.assertEqual(preview.json()["detected_mapping"]["联系电话"], "phone")

        changed_mapping = {**preview.json()["detected_mapping"], "当前学校": ""}
        changed_after_preview = self.client.post(
            "/api/v1/customers/import/apply",
            headers=consultant_headers,
            files=files,
            data={
                "column_mapping": json.dumps(changed_mapping),
                "preview_token": preview.json()["preview_token"],
            },
        )
        self.assertEqual(changed_after_preview.status_code, 422, changed_after_preview.text)
        self.assertIn("字段对应已变化", changed_after_preview.text)

        applied = self.client.post(
            "/api/v1/customers/import/apply",
            headers=consultant_headers,
            files=files,
            data={
                "owner_id": str(self.other_consultant_id),
                "column_mapping": json.dumps(preview.json()["detected_mapping"]),
                "preview_token": preview.json()["preview_token"],
            },
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()["create_count"], 2)
        batch_id = applied.json()["batch_id"]
        repeated = self.client.post(
            "/api/v1/customers/import/apply",
            headers=consultant_headers,
            files=files,
            data={
                "column_mapping": json.dumps(preview.json()["detected_mapping"]),
                "preview_token": preview.json()["preview_token"],
            },
        )
        self.assertEqual(repeated.status_code, 422, repeated.text)
        self.assertIn("已经确认过", repeated.text)
        customers = self.client.get("/api/v1/customers", headers=consultant_headers).json()
        self.assertEqual(len(customers), 2)
        other_headers = self.headers("13870000002", "other-test")
        self.assertEqual(self.client.get("/api/v1/customers", headers=other_headers).json(), [])

        page = self.client.get("/customer-pool")
        script = self.client.get("/static/customer_pool.js")
        self.assertIn(b'openImportBtn', page.content)
        self.assertIn(b'importMappingGrid', page.content)
        self.assertIn(b'applyCustomerImportBtn', page.content)
        self.assertIn(b'/customers/import/preview', script.content)
        self.assertIn(b'/customers/import/batches/', script.content)

        duplicate_preview = self.client.post(
            "/api/v1/customers/import/preview", headers=consultant_headers, files=files
        )
        self.assertEqual(duplicate_preview.json()["skip_count"], 2)
        records = self.client.get(
            f"/api/v1/customers/import/batches/{batch_id}/records", headers=consultant_headers
        )
        self.assertEqual(records.status_code, 200, records.text)
        self.assertEqual(len(records.json()), 2)

        reverted = self.client.post(
            f"/api/v1/customers/import/batches/{batch_id}/revert", headers=consultant_headers
        )
        self.assertEqual(reverted.status_code, 200, reverted.text)
        self.assertEqual(reverted.json()["reverted"], 2)
        self.assertEqual(reverted.json()["status"], "reverted")
        self.assertEqual(self.client.get("/api/v1/customers", headers=consultant_headers).json(), [])

    def test_principal_can_run_personal_sales_flow_and_import_to_self(self) -> None:
        principal_headers = self.headers("13870000004", "principal-test")
        consultant_headers = self.headers("13870000000", "consultant-test")
        created = self.client.post(
            "/api/v1/customers",
            headers=principal_headers,
            json={
                "parent_name": "校长自有客户",
                "student_name": "小林",
                "student_grade": "初一",
                "intent_subject": "数学",
                "target_course_type": "group_class",
                "lead_source": "parent_referral",
                "phone": "13970000040",
                "has_previous_tutoring": False,
                "is_learning_elsewhere": False,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["owner_id"], str(self.principal_id))
        self.assertTrue(created.json()["can_edit"])

        now = datetime.now(timezone.utc)
        followup = self.client.post(
            "/api/v1/followups",
            headers=principal_headers,
            json={
                "customer_id": created.json()["customer_id"],
                "followup_time": now.isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "invalid_reason": None,
                "stage_at_followup": "contacted_wait_invite",
                "surface_feedback": "家长愿意继续了解",
                "primary_objection": "need_consideration",
                "communication_summary": "已介绍课程安排，等待确认时间。",
                "next_action": "明天下午再次联系",
                "next_followup_at": datetime.fromtimestamp(
                    now.timestamp() + 86400,
                    timezone.utc,
                ).isoformat(),
            },
        )
        self.assertEqual(followup.status_code, 201, followup.text)

        imported_file = self.xlsx_file(
            ["家长姓名", "学生年级", "意向科目", "联系电话", "来源"],
            [["校长导入客户", "五年级", "英语", "13970000041", "转介绍"]],
        )
        files = {
            "file": (
                "principal-customers.xlsx",
                imported_file,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=principal_headers,
            files=files,
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        applied = self.client.post(
            "/api/v1/customers/import/apply",
            headers=principal_headers,
            files=files,
            data={
                "column_mapping": json.dumps(preview.json()["detected_mapping"]),
                "preview_token": preview.json()["preview_token"],
            },
        )
        self.assertEqual(applied.status_code, 200, applied.text)

        consultant_customer = self.client.post(
            "/api/v1/customers",
            headers=consultant_headers,
            json={
                "parent_name": "咨询师客户",
                "student_grade": "初二",
                "intent_subject": "物理",
                "lead_source": "ad_lead",
                "phone": "13970000042",
                "has_previous_tutoring": False,
                "is_learning_elsewhere": False,
            },
        )
        self.assertEqual(consultant_customer.status_code, 201, consultant_customer.text)
        readonly_update = self.client.patch(
            f"/api/v1/customers/{consultant_customer.json()['customer_id']}",
            headers=principal_headers,
            json={"current_learning_status": "不允许校长改写他人记录"},
        )
        self.assertEqual(readonly_update.status_code, 403, readonly_update.text)

        dashboard = self.client.get("/api/v1/dashboard/manager", headers=principal_headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        self.assertEqual(dashboard.json()["total_customers"], 3)
        self.assertEqual(dashboard.json()["total_followups"], 1)
        self.assertEqual(dashboard.json()["valid_contact_rate"], 1.0)

    def test_smart_mapping_validation_and_same_family_warning(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = (
            "联系人,孩子,手机,就读年级,学科,旧系统备注\n"
            "王女士,王小一,13970000001,初一,数学,首次咨询\n"
            "王女士,王小一,13970000001,初一,数学,重复行\n"
            ",,13970000002,初二,英语,缺少姓名\n"
            "赵女士,赵同学,,初三,物理,缺少电话\n"
            "王女士,王小二,13970000001,四年级,英语,同一家长不同孩子\n"
        ).encode("utf-8")
        preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files={"file": ("old.csv", content, "text/csv")},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        report = preview.json()
        self.assertEqual(report["create_count"], 2)
        self.assertEqual(report["skip_count"], 1)
        self.assertEqual(report["invalid_count"], 2)
        self.assertIn("旧系统备注", report["unmapped_headers"])
        self.assertTrue(any("相同联系电话" in warning for item in report["items"] for warning in item["warnings"]))

        manual_content = "客户称呼,号码\n周女士,13970000003\n".encode("utf-8")
        without_mapping = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files={"file": ("manual.csv", manual_content, "text/csv")},
        )
        self.assertEqual(without_mapping.json()["invalid_count"], 1)
        with_mapping = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files={"file": ("manual.csv", manual_content, "text/csv")},
            data={"column_mapping": '{"客户称呼":"parent_name","号码":"phone"}'},
        )
        self.assertEqual(with_mapping.status_code, 200, with_mapping.text)
        self.assertEqual(with_mapping.json()["create_count"], 1)

    def test_k12_legacy_sheet_can_safely_import_horizontal_followups(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = self.xlsx_file(
            ["客户等级", "姓名", "电话", "学校", "微信添加情况", "跟进情况1", "跟进情况2", "", ""],
            [["A3", "测试学生", "13970000009", "测试小学", "是", "首次了解 11.26", "暂不考虑 12.3", "约定再联系 1.5", "后续备注"]],
        )
        preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files={
                "file": (
                    "legacy-followups.xlsx",
                    content,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        report = preview.json()
        self.assertEqual(report["create_count"], 1)
        self.assertEqual(report["detected_mapping"]["姓名"], "student_name")
        self.assertEqual(report["detected_mapping"]["电话"], "phone")
        self.assertEqual(report["detected_mapping"]["学校"], "current_school")
        self.assertNotIn("客户等级", report["detected_mapping"])
        self.assertIn("跟进情况1", report["unmapped_headers"])
        self.assertEqual(report["historical_followup_count"], 0)
        self.assertTrue(any("年级未填写" in warning for warning in report["items"][0]["warnings"]))

        script = self.client.get("/static/customer_pool.js")
        self.assertIn("是否迁移由上方", script.text)

        base_applied = self.client.post(
            "/api/v1/customers/import/apply",
            headers=consultant_headers,
            files={"file": ("legacy-followups.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={
                "column_mapping": json.dumps(report["detected_mapping"]),
                "preview_token": report["preview_token"],
            },
        )
        self.assertEqual(base_applied.status_code, 200, base_applied.text)

        history_preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files={"file": ("legacy-followups.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"import_history": "true", "history_start_year": "2025"},
        )
        self.assertEqual(history_preview.status_code, 200, history_preview.text)
        history_report = history_preview.json()
        self.assertEqual(history_report["create_count"], 0)
        self.assertEqual(history_report["skip_count"], 1)
        self.assertEqual(history_report["historical_followup_count"], 4)
        self.assertEqual(history_report["undated_historical_followup_count"], 1)

        history_applied = self.client.post(
            "/api/v1/customers/import/apply",
            headers=consultant_headers,
            files={"file": ("legacy-followups.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={
                "column_mapping": json.dumps(history_report["detected_mapping"]),
                "preview_token": history_report["preview_token"],
                "import_history": "true",
                "history_start_year": "2025",
            },
        )
        self.assertEqual(history_applied.status_code, 200, history_applied.text)
        customer_id = self.client.get("/api/v1/customers", headers=consultant_headers).json()[0]["customer_id"]
        histories = self.client.get(
            f"/api/v1/customers/{customer_id}/imported-followups", headers=consultant_headers
        )
        self.assertEqual(histories.status_code, 200, histories.text)
        history_items = histories.json()
        self.assertEqual(len(history_items), 4)
        self.assertEqual({item["consultant_id"] for item in history_items}, {str(self.consultant_id)})
        self.assertEqual(
            {item["occurred_at"][:10] for item in history_items if item["occurred_at"]},
            {"2025-11-26", "2025-12-03", "2026-01-05"},
        )
        self.assertEqual(sum(item["occurred_at"] is None for item in history_items), 1)

        readiness = self.client.get(
            f"/api/v1/customers/{customer_id}/feature-readiness", headers=consultant_headers
        )
        self.assertFalse(readiness.json()["knowledge_ready"])
        self.assertFalse(readiness.json()["has_valid_followup"])
        workbench = self.client.get("/static/followup_workbench.js").text
        self.assertNotIn("客户，建议先围绕学习现状", workbench)

    def test_privacy_preview_replaces_all_raw_customer_values_with_synthetic_profiles(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        raw_name = "敏感学生姓名"
        raw_phone = "13971234567"
        raw_school = "敏感学校全称"
        raw_followup = "家长拒绝并约定下周再次联系 7.15"
        content = self.xlsx_file(
            ["姓名", "电话", "学校", "跟进情况1", "某公司自定义标签"],
            [[raw_name, raw_phone, raw_school, raw_followup, "内部标签秘密值"]],
        )
        response = self.client.post(
            "/api/v1/customers/import/privacy-preview",
            headers=consultant_headers,
            files={
                "file": (
                    "包含机构名称的敏感文件.xlsx",
                    content,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertFalse(report["raw_values_included"])
        self.assertTrue(report["external_send_ready"])
        self.assertEqual(report["row_count"], 1)
        self.assertEqual(report["column_count"], 5)

        external_payload = json.dumps(report["ai_payload"], ensure_ascii=False)
        for sensitive_value in [
            raw_name,
            raw_phone,
            raw_school,
            raw_followup,
            "内部标签秘密值",
            "包含机构名称的敏感文件",
            "某公司自定义标签",
        ]:
            self.assertNotIn(sensitive_value, external_payload)
        self.assertIn("学生称呼列", external_payload)
        self.assertIn("138****0001", external_payload)
        self.assertIn("历史跟进列", external_payload)
        self.assertIn("自定义业务列", external_payload)

        page = self.client.get("/customer-pool")
        script = self.client.get("/static/customer_pool.js")
        self.assertIn(b"previewPrivacyPackageBtn", page.content)
        self.assertIn("当前没有向外部模型发送任何内容", script.text)

    def test_privacy_preview_rewrites_nonstandard_business_headers_locally(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = self.xlsx_file(
            ["妈妈称谓", "娃名", "咨询方向", "家长手机号", "是否在培", "沟通日志"],
            [["家长甲", "学生甲", "数学", "13970000008", "是", "8月1日已沟通"]],
        )
        response = self.client.post(
            "/api/v1/customers/import/privacy-preview",
            headers=consultant_headers,
            files={
                "file": (
                    "legacy.xlsx",
                    content,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        safe_headers = [
            column["safe_header"] for column in response.json()["ai_payload"]["columns"]
        ]
        self.assertEqual(
            safe_headers,
            [
                "家长称呼列",
                "学生称呼列",
                "意向科目列",
                "联系电话列",
                "其他机构状态列",
                "历史跟进列",
            ],
        )

    def test_ai_mapping_only_sends_privacy_package_and_requires_manual_preview(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        custom_header = "本校对象一"
        raw_name = "敏感学生姓名"
        raw_phone = "13971234567"
        content = self.xlsx_file(
            [custom_header, "联系电话"],
            [[raw_name, raw_phone]],
        )
        files = {
            "file": (
                "包含客户隐私的导入表.xlsx",
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        gateway = ImportMappingGateway()
        with patch(
            "app.api.v1.endpoints.customer_imports.configured_model_gateway",
            return_value=gateway,
        ):
            response = self.client.post(
                "/api/v1/customers/import/ai-mapping",
                headers=consultant_headers,
                files=files,
            )

        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertTrue(report["model_enhanced"])
        self.assertEqual(report["table_structure"], "one_customer_per_row")
        self.assertEqual(report["detected_mapping"][custom_header], "student_name")
        self.assertEqual(report["detected_mapping"]["联系电话"], "phone")
        self.assertEqual(len(gateway.calls), 1)
        self.assertEqual(gateway.calls[0]["timeout_seconds"], 20.0)
        safe_columns = gateway.calls[0]["payload"]["privacy_package"]["columns"]
        self.assertEqual(safe_columns[0]["safe_header"], "自定义业务列")
        self.assertEqual(
            gateway.calls[0]["payload"]["locally_resolved_columns"],
            [{"column_id": "C2", "target_field": "phone"}],
        )
        external_payload = json.dumps(gateway.calls[0]["payload"], ensure_ascii=False)
        for sensitive_value in (
            custom_header,
            raw_name,
            raw_phone,
            "包含客户隐私的导入表",
        ):
            self.assertNotIn(sensitive_value, external_payload)

        db = self.session_factory()
        self.assertEqual(db.scalars(select(Customer)).all(), [])
        audit = db.scalar(
            select(OperationAuditLog).where(
                OperationAuditLog.action == "customer.import.ai_mapping"
            )
        )
        self.assertIsNotNone(audit)
        audit_payload = json.dumps(audit.details, ensure_ascii=False)
        for sensitive_value in (custom_header, raw_name, raw_phone):
            self.assertNotIn(sensitive_value, audit_payload)
        self.assertEqual(audit.details["token_input"], 88)
        db.close()

        preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=consultant_headers,
            files=files,
            data={"column_mapping": json.dumps(report["detected_mapping"], ensure_ascii=False)},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["create_count"], 1)

    def test_repeated_ai_mapping_uses_local_fallback_during_cooldown(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = self.xlsx_file(
            ["陌生学生列", "联系电话"],
            [["敏感学生姓名", "13971234567"]],
        )
        files = {
            "file": (
                "customers.xlsx",
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        gateway = ImportMappingGateway()
        with patch(
            "app.api.v1.endpoints.customer_imports.configured_model_gateway",
            return_value=gateway,
        ):
            first = self.client.post(
                "/api/v1/customers/import/ai-mapping",
                headers=consultant_headers,
                files=files,
            )
            second = self.client.post(
                "/api/v1/customers/import/ai-mapping",
                headers=consultant_headers,
                files=files,
            )

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(len(gateway.calls), 1)
        self.assertFalse(second.json()["model_attempted"])
        self.assertEqual(second.json()["fallback_reason"], "retry_cooldown")
        self.assertNotIn("陌生学生列", second.json()["detected_mapping"])
        self.assertEqual(second.json()["detected_mapping"]["联系电话"], "phone")

    def test_ai_timeout_keeps_locally_rewritten_nonstandard_mapping(self) -> None:
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = self.xlsx_file(
            ["妈妈称谓", "娃名", "家长手机号", "沟通日志"],
            [["家长甲", "学生甲", "13970000009", "8月1日已沟通"]],
        )
        gateway = TimeoutImportMappingGateway()
        with patch(
            "app.api.v1.endpoints.customer_imports.configured_model_gateway",
            return_value=gateway,
        ):
            response = self.client.post(
                "/api/v1/customers/import/ai-mapping",
                headers=consultant_headers,
                files={
                    "file": (
                        "legacy.xlsx",
                        content,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertFalse(report["model_enhanced"])
        self.assertEqual(report["fallback_reason"], "timeout")
        self.assertEqual(
            report["detected_mapping"],
            {
                "妈妈称谓": "parent_name",
                "娃名": "student_name",
                "家长手机号": "phone",
            },
        )
        self.assertEqual(len(gateway.calls), 1)

    def test_manager_assignment_permissions_and_active_customer_retention(self) -> None:
        manager_headers = self.headers("13870000001", "manager-test")
        consultant_headers = self.headers("13870000000", "consultant-test")
        content = self.xlsx_file(
            ["家长", "学生", "电话", "年级", "科目"],
            [["陈女士", "陈同学", "13970000005", "初二", "数学"]],
        )
        files = {
            "file": (
                "manager.xlsx",
                content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        missing_owner = self.client.post("/api/v1/customers/import/preview", headers=manager_headers, files=files)
        self.assertEqual(missing_owner.status_code, 422, missing_owner.text)

        direct_apply = self.client.post(
            "/api/v1/customers/import/apply",
            headers=manager_headers,
            files=files,
            data={"owner_id": str(self.consultant_id)},
        )
        self.assertEqual(direct_apply.status_code, 422, direct_apply.text)

        valid_preview = self.client.post(
            "/api/v1/customers/import/preview",
            headers=manager_headers,
            files=files,
            data={"owner_id": str(self.consultant_id)},
        )
        self.assertEqual(valid_preview.status_code, 200, valid_preview.text)

        applied = self.client.post(
            "/api/v1/customers/import/apply",
            headers=manager_headers,
            files=files,
            data={
                "owner_id": str(self.consultant_id),
                "column_mapping": json.dumps(valid_preview.json()["detected_mapping"]),
                "preview_token": valid_preview.json()["preview_token"],
            },
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        batch_id = applied.json()["batch_id"]
        customer_id = self.client.get("/api/v1/customers", headers=consultant_headers).json()[0]["customer_id"]

        db = self.session_factory()
        db.add(
            CustomerStageLog(
                customer_id=UUID(customer_id),
                from_stage=CustomerStage.NEW_LEAD,
                to_stage=CustomerStage.FIRST_CONTACT,
                changed_by=self.consultant_id,
                reason="测试业务活动",
                created_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
        db.close()

        self.assertEqual(
            self.client.get(
                f"/api/v1/customers/import/batches/{batch_id}/records", headers=consultant_headers
            ).status_code,
            403,
        )
        reverted = self.client.post(
            f"/api/v1/customers/import/batches/{batch_id}/revert", headers=manager_headers
        )
        self.assertEqual(reverted.status_code, 200, reverted.text)
        self.assertEqual(reverted.json()["reverted"], 0)
        self.assertEqual(reverted.json()["retained"], 1)
        self.assertEqual(reverted.json()["status"], "partially_reverted")
        self.assertEqual(len(self.client.get("/api/v1/customers", headers=consultant_headers).json()), 1)

        db = self.session_factory()
        batch = db.get(CustomerImportBatch, UUID(batch_id))
        audits = db.scalars(
            select(OperationAuditLog).where(OperationAuditLog.entity_id == str(batch.batch_id))
        ).all()
        self.assertEqual(batch.status, CustomerImportBatchStatus.PARTIALLY_REVERTED)
        self.assertEqual({audit.action for audit in audits}, {"customer.import", "customer.revert_import_batch"})
        db.close()


if __name__ == "__main__":
    unittest.main()
