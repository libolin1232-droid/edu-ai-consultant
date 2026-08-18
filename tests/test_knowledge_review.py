import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import UUID

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.config import settings
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.knowledge import (
    KnowledgeImportBatch,
    KnowledgeImportBatchStatus,
    KnowledgeItem,
    KnowledgeItemType,
    KnowledgeItemVersion,
    KnowledgeReviewStatus,
)
from app.models.system import OperationAuditLog
from app.models.user import User, UserRole, UserStatus
from app.scripts.seed_knowledge_data import queue_seed_import
from tests.support import create_team_workspace


class KnowledgeReviewTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_ai_model_provider = settings.ai_model_provider
        settings.ai_model_provider = "disabled"
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        self.manager = User(
            name="Review Manager",
            mobile="13850000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.consultant = User(
            name="Review Consultant",
            mobile="13850000000",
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
        self.published_item = KnowledgeItem(
            item_type=KnowledgeItemType.SALES,
            title="Published objection guidance",
            category="objection",
            objection="price_high",
            content="Explain value before discussing price.",
            review_status=KnowledgeReviewStatus.PUBLISHED,
            is_active=True,
        )
        db.add(self.published_item)
        db.commit()
        self.published_id = str(self.published_item.knowledge_id)
        self.consultant_id = str(self.consultant.user_id)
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
        settings.ai_model_provider = self.original_ai_model_provider

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"mobile": mobile, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_new_item_requires_review_and_publish_before_consultant_can_use_it(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        created = self.client.post(
            "/api/v1/knowledge",
            headers=manager_headers,
            json={
                "item_type": "sales",
                "title": "New review guidance",
                "category": "objection",
                "objection": "need_consideration",
                "content": "Ask what the parent still needs to confirm.",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        item = created.json()
        self.assertEqual(item["review_status"], "pending_review")
        self.assertFalse(item["is_active"])
        item_id = item["knowledge_id"]

        self.assertEqual(self.client.get(f"/api/v1/knowledge/{item_id}", headers=consultant_headers).status_code, 404)
        reviewed = self.client.post(
            f"/api/v1/knowledge/review/{item_id}/decision",
            headers=manager_headers,
            json={"decision": "approve"},
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["review_status"], "approved")
        self.assertFalse(reviewed.json()["is_active"])

        published = self.client.post(
            "/api/v1/knowledge/review/publish",
            headers=manager_headers,
            json={"knowledge_ids": [item_id]},
        )
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(published.json()["published"], 1)
        visible = self.client.get(f"/api/v1/knowledge/{item_id}", headers=consultant_headers)
        self.assertEqual(visible.status_code, 200, visible.text)
        self.assertEqual(visible.json()["review_status"], "published")

    def test_customer_owner_can_record_usage_while_manager_remains_read_only(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        customer = self.client.post(
            "/api/v1/customers",
            headers=consultant_headers,
            json={
                "parent_name": "Owner Parent",
                "student_name": "Owner Student",
                "student_grade": "初一",
                "intent_subject": "英语",
                "lead_source": "ad_lead",
                "phone": "13950000001",
            },
        )
        self.assertEqual(customer.status_code, 201, customer.text)
        customer_id = customer.json()["customer_id"]
        now = datetime.now(timezone.utc)
        followup_payload = {
            "customer_id": customer_id,
            "followup_time": now.isoformat(),
            "channel": "phone",
            "is_valid_contact": True,
            "stage_at_followup": "first_contact",
            "surface_feedback": "咨询师已完成沟通记录。",
            "primary_objection": "price_high",
            "communication_summary": "家长希望了解英语学习方法。",
            "next_action": "由客户负责人继续跟进",
            "next_followup_at": (now + timedelta(days=1)).isoformat(),
        }
        manager_attempt = self.client.post(
            "/api/v1/followups",
            headers=manager_headers,
            json=followup_payload,
        )
        self.assertEqual(manager_attempt.status_code, 403, manager_attempt.text)

        followup = self.client.post(
            "/api/v1/followups",
            headers=consultant_headers,
            json=followup_payload,
        )
        self.assertEqual(followup.status_code, 201, followup.text)

        usage = self.client.post(
            f"/api/v1/knowledge/{self.published_id}/usage-events",
            headers=consultant_headers,
            json={
                "event_type": "adopted",
                "customer_id": customer_id,
                "followup_id": followup.json()["followup_id"],
            },
        )
        self.assertEqual(usage.status_code, 201, usage.text)
        self.assertEqual(usage.json()["recorded_by"], self.consultant_id)

    def test_published_edit_returns_to_review_and_rejection_requires_notes(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        edited = self.client.patch(
            f"/api/v1/knowledge/{self.published_id}",
            headers=manager_headers,
            json={"content": "Updated content needs review."},
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["review_status"], "pending_review")
        self.assertFalse(edited.json()["is_active"])

        no_notes = self.client.post(
            f"/api/v1/knowledge/review/{self.published_id}/decision",
            headers=manager_headers,
            json={"decision": "request_changes", "notes": ""},
        )
        self.assertEqual(no_notes.status_code, 422, no_notes.text)
        changes = self.client.post(
            f"/api/v1/knowledge/review/{self.published_id}/decision",
            headers=manager_headers,
            json={"decision": "request_changes", "notes": "Clarify the diagnostic question."},
        )
        self.assertEqual(changes.status_code, 200, changes.text)
        self.assertEqual(changes.json()["review_status"], "changes_requested")

    def test_version_history_and_safe_restore_require_review_before_reuse(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        created = self.client.post(
            "/api/v1/knowledge",
            headers=manager_headers,
            json={
                "item_type": "sales",
                "title": "Versioned objection guidance",
                "category": "objection",
                "content": "Original reviewed content.",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        knowledge_id = created.json()["knowledge_id"]

        versions = self.client.get(
            f"/api/v1/knowledge/{knowledge_id}/versions",
            headers=manager_headers,
        )
        self.assertEqual(versions.status_code, 200, versions.text)
        self.assertEqual(len(versions.json()), 1)
        self.assertEqual(versions.json()[0]["change_type"], "created")
        self.assertEqual(versions.json()[0]["snapshot"]["content"], "Original reviewed content.")
        denied = self.client.get(
            f"/api/v1/knowledge/{knowledge_id}/versions",
            headers=consultant_headers,
        )
        self.assertEqual(denied.status_code, 403)

        approved = self.client.post(
            f"/api/v1/knowledge/review/{knowledge_id}/decision",
            headers=manager_headers,
            json={"decision": "approve", "notes": "Initial review passed."},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        published = self.client.post(
            "/api/v1/knowledge/review/publish",
            headers=manager_headers,
            json={"knowledge_ids": [knowledge_id]},
        )
        self.assertEqual(published.json()["published"], 1)
        edited = self.client.patch(
            f"/api/v1/knowledge/{knowledge_id}",
            headers=manager_headers,
            json={"content": "Later content that should be replaced."},
        )
        self.assertEqual(edited.status_code, 200, edited.text)

        history = self.client.get(
            f"/api/v1/knowledge/{knowledge_id}/versions",
            headers=manager_headers,
        ).json()
        self.assertEqual(
            [version["change_type"] for version in reversed(history)],
            ["created", "review_approve", "published", "edited"],
        )

        empty_reason = self.client.post(
            f"/api/v1/knowledge/{knowledge_id}/versions/1/restore",
            headers=manager_headers,
            json={"reason": ""},
        )
        self.assertEqual(empty_reason.status_code, 422)
        restored = self.client.post(
            f"/api/v1/knowledge/{knowledge_id}/versions/1/restore",
            headers=manager_headers,
            json={"reason": "恢复审核通过前的原始内容并重新核对。"},
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        restored_body = restored.json()
        self.assertEqual(restored_body["restored_from_version"], 1)
        self.assertEqual(restored_body["new_version_number"], 5)
        self.assertEqual(restored_body["item"]["content"], "Original reviewed content.")
        self.assertEqual(restored_body["item"]["review_status"], "pending_review")
        self.assertFalse(restored_body["item"]["is_active"])

        hidden_from_consultant = self.client.get(
            f"/api/v1/knowledge/{knowledge_id}",
            headers=consultant_headers,
        )
        self.assertEqual(hidden_from_consultant.status_code, 404)
        missing_version = self.client.post(
            f"/api/v1/knowledge/{knowledge_id}/versions/999/restore",
            headers=manager_headers,
            json={"reason": "测试不存在的版本。"},
        )
        self.assertEqual(missing_version.status_code, 404)

        db = self.session_factory()
        stored_versions = list(
            db.scalars(
                select(KnowledgeItemVersion)
                .where(KnowledgeItemVersion.knowledge_id == UUID(knowledge_id))
                .order_by(KnowledgeItemVersion.version_number)
            ).all()
        )
        self.assertEqual(len(stored_versions), 5)
        self.assertEqual(stored_versions[-1].change_type, "restored")
        self.assertEqual(stored_versions[-1].change_notes, "恢复审核通过前的原始内容并重新核对。")
        audit = db.scalar(
            select(OperationAuditLog).where(
                OperationAuditLog.action == "knowledge.restore_version",
                OperationAuditLog.entity_id == knowledge_id,
            )
        )
        self.assertIsNotNone(audit)
        self.assertEqual(audit.details["restored_from_version"], 1)
        db.close()

    def test_import_batch_can_partially_publish_and_revert_without_deleting_history(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        imported = self.client.post("/api/v1/knowledge/import/seed-apply", headers=manager_headers)
        self.assertEqual(imported.status_code, 200, imported.text)
        body = imported.json()
        self.assertGreater(body["created"], 0)
        self.assertIsNotNone(body["batch_id"])

        queue = self.client.get(
            f"/api/v1/knowledge/review/queue?batch_id={body['batch_id']}",
            headers=manager_headers,
        )
        self.assertEqual(queue.status_code, 200, queue.text)
        batch_items = queue.json()["items"]
        self.assertEqual(len(batch_items), body["created"])
        approved_ids = [item["knowledge_id"] for item in batch_items[:2]]
        for item_id in approved_ids:
            approved = self.client.post(
                f"/api/v1/knowledge/review/{item_id}/decision",
                headers=manager_headers,
                json={"decision": "approve"},
            )
            self.assertEqual(approved.status_code, 200, approved.text)

        partial = self.client.post(
            "/api/v1/knowledge/review/publish",
            headers=manager_headers,
            json={"batch_id": body["batch_id"]},
        )
        self.assertEqual(partial.status_code, 200, partial.text)
        self.assertEqual(partial.json()["published"], 2)

        batch_id = UUID(body["batch_id"])
        db = self.session_factory()
        batch = db.get(KnowledgeImportBatch, batch_id)
        self.assertEqual(batch.status, KnowledgeImportBatchStatus.PARTIALLY_PUBLISHED)
        db.close()

        reverted = self.client.post(
            f"/api/v1/knowledge/import/batches/{body['batch_id']}/revert",
            headers=manager_headers,
        )
        self.assertEqual(reverted.status_code, 200, reverted.text)
        self.assertEqual(reverted.json()["archived"], body["created"])
        db = self.session_factory()
        statuses = set(
            db.scalars(
                select(KnowledgeItem.review_status).where(KnowledgeItem.import_batch_id == batch_id)
            ).all()
        )
        self.assertEqual(statuses, {KnowledgeReviewStatus.ARCHIVED})
        self.assertEqual(db.get(KnowledgeImportBatch, batch_id).status, KnowledgeImportBatchStatus.REVERTED)
        db.close()

    def test_review_permissions_and_page_contract(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        self.assertEqual(self.client.get("/api/v1/knowledge/review/queue", headers=manager_headers).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/knowledge/review/queue", headers=consultant_headers).status_code, 403)
        page = self.client.get("/knowledge-admin")
        shared_script = self.client.get("/static/app_shared.js")
        script = self.client.get("/static/knowledge_admin.js")
        self.assertIn(b'knowledgeReviewPanel', page.content)
        self.assertIn(b'reviewDialog', page.content)
        self.assertIn(b'template-download', page.content)
        self.assertIn(b'/static/app_shared.js', page.content)
        self.assertIn(b'escapeHtml', shared_script.content)
        self.assertIn(b'/review/publish', script.content)
        self.assertIn(b'/import/batches', script.content)
        self.assertIn(b'warning_count', script.content)

    def test_seed_script_queues_items_for_review(self) -> None:
        db = self.session_factory()
        result = queue_seed_import(db)
        self.assertGreater(result["created"], 0)
        batch_id = result["batch_id"]
        items = db.scalars(select(KnowledgeItem).where(KnowledgeItem.import_batch_id == batch_id)).all()
        self.assertEqual(len(items), result["created"])
        self.assertTrue(all(item.review_status == KnowledgeReviewStatus.PENDING_REVIEW for item in items))
        self.assertTrue(all(item.is_active is False for item in items))
        repeated = queue_seed_import(db)
        self.assertEqual(repeated["created"], 0)
        self.assertEqual(repeated["skipped"], result["total"])
        self.assertIsNone(repeated["batch_id"])
        db.close()

    def test_downloadable_templates_can_be_previewed_again(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        media_types = {
            "md": "text/markdown",
            "csv": "text/csv",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
        for file_format, media_type in media_types.items():
            with self.subTest(file_format=file_format):
                template = self.client.get(
                    f"/api/v1/knowledge/import/template?format={file_format}",
                    headers=manager_headers,
                )
                self.assertEqual(template.status_code, 200, template.text)
                self.assertIn(media_type, template.headers["content-type"])
                self.assertIn(f"knowledge_import_template.{file_format}", template.headers["content-disposition"])
                preview = self.client.post(
                    "/api/v1/knowledge/import/file-preview",
                    headers=manager_headers,
                    files={"file": (f"template.{file_format}", template.content, media_type)},
                )
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.json()["total"], 2)
                self.assertEqual(preview.json()["invalid_count"], 0)
        denied = self.client.get("/api/v1/knowledge/import/template", headers=consultant_headers)
        self.assertEqual(denied.status_code, 403)

    def test_similarity_and_compliance_warnings_are_kept_for_review(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        csv_content = (
            "item_type,title,category,content,source_file,priority\n"
            "sales,Published objection guidance v2,objection,保证提分并使用限时优惠促进报名,,P1\n"
        ).encode("utf-8")
        preview = self.client.post(
            "/api/v1/knowledge/import/file-preview",
            headers=manager_headers,
            files={"file": ("warning.csv", csv_content, "text/csv")},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        report = preview.json()
        self.assertEqual(report["create_count"], 1)
        self.assertEqual(report["warning_count"], 1)
        warnings = report["items"][0]["warnings"]
        self.assertTrue(any("疑似" in warning for warning in warnings))
        self.assertTrue(any("保证提分" in warning for warning in warnings))
        self.assertTrue(any("限时优惠" in warning for warning in warnings))
        self.assertTrue(any("来源" in warning for warning in warnings))

        applied = self.client.post(
            "/api/v1/knowledge/import/file-apply",
            headers=manager_headers,
            files={"file": ("warning.csv", csv_content, "text/csv")},
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        db = self.session_factory()
        imported = db.scalar(
            select(KnowledgeItem).where(KnowledgeItem.import_batch_id == UUID(applied.json()["batch_id"]))
        )
        self.assertIn("导入提示", imported.review_notes)
        self.assertIn("保证提分", imported.review_notes)
        db.close()

    def test_import_publish_ai_reference_and_adoption_work_as_one_flow(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        consultant_headers = self.headers("13850000000", "consultant-test")
        customer = self.client.post(
            "/api/v1/customers",
            headers=consultant_headers,
            json={
                "parent_name": "End-to-end Parent",
                "student_name": "End-to-end Student",
                "student_grade": "初二",
                "intent_subject": "数学",
                "lead_source": "ad_lead",
                "phone": "13950000000",
                "current_school": "端到端测试中学",
                "current_score_level": "方程基础薄弱",
            },
        )
        self.assertEqual(customer.status_code, 201, customer.text)
        customer_id = customer.json()["customer_id"]

        csv_content = (
            "item_type,title,category,grade,subject,content,source_file,priority\n"
            "subject,初二数学方程诊断验收资料,学科诊断,初二,数学,先判断等式概念再检查移项和计算错误,教研验收资料,P1\n"
        ).encode("utf-8")
        imported = self.client.post(
            "/api/v1/knowledge/import/file-apply",
            headers=manager_headers,
            files={"file": ("acceptance.csv", csv_content, "text/csv")},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        batch_id = imported.json()["batch_id"]
        queue = self.client.get(
            f"/api/v1/knowledge/review/queue?batch_id={batch_id}",
            headers=manager_headers,
        )
        knowledge_id = queue.json()["items"][0]["knowledge_id"]

        recommendation_payload = {"customer_id": customer_id, "limit": 10}
        before_publish = self.client.post(
            "/api/v1/knowledge/recommendations",
            headers=consultant_headers,
            json=recommendation_payload,
        )
        self.assertNotIn(
            knowledge_id,
            {item["knowledge_id"] for item in before_publish.json()["items"]},
        )

        approved = self.client.post(
            f"/api/v1/knowledge/review/{knowledge_id}/decision",
            headers=manager_headers,
            json={"decision": "approve", "notes": "端到端验收通过"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        published = self.client.post(
            "/api/v1/knowledge/review/publish",
            headers=manager_headers,
            json={"knowledge_ids": [knowledge_id]},
        )
        self.assertEqual(published.json()["published"], 1)

        after_publish = self.client.post(
            "/api/v1/knowledge/recommendations",
            headers=consultant_headers,
            json=recommendation_payload,
        )
        self.assertIn(
            knowledge_id,
            {item["knowledge_id"] for item in after_publish.json()["items"]},
        )

        now = datetime.now(timezone.utc)
        followup = self.client.post(
            "/api/v1/followups",
            headers=consultant_headers,
            json={
                "customer_id": customer_id,
                "followup_time": now.isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "stage_at_followup": "first_contact",
                "surface_feedback": "家长希望先了解孩子方程薄弱点。",
                "primary_objection": "price_high",
                "communication_summary": "需要先建立学科诊断价值。",
                "next_action": "发送诊断说明并预约测评",
                "next_followup_at": (now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(followup.status_code, 201, followup.text)
        followup_id = followup.json()["followup_id"]
        suggestion = self.client.post(
            f"/api/v1/ai/followups/{followup_id}/suggestions",
            headers=consultant_headers,
        )
        self.assertEqual(suggestion.status_code, 201, suggestion.text)
        suggestion_body = suggestion.json()
        self.assertIsNone(suggestion_body["model_provider"])
        self.assertFalse(suggestion_body["raw_json"]["model_enhanced"])
        workbench_page = self.client.get("/followup-workbench")
        workbench_script = self.client.get("/static/followup_workbench.js")
        self.assertIn(b"/static/app_shared.js", workbench_page.content)
        self.assertIn("规则与已发布知识库建议", workbench_script.content.decode("utf-8"))
        self.assertIn(
            knowledge_id,
            {item["knowledge_id"] for item in suggestion_body["referenced_knowledge"]},
        )

        adopted = self.client.post(
            f"/api/v1/knowledge/{knowledge_id}/usage-events",
            headers=consultant_headers,
            json={
                "event_type": "adopted",
                "customer_id": customer_id,
                "followup_id": followup_id,
                "suggestion_id": suggestion_body["suggestion_id"],
            },
        )
        self.assertEqual(adopted.status_code, 201, adopted.text)
        usage = self.client.get("/api/v1/knowledge/usage-summary", headers=manager_headers)
        summary = {item["knowledge_id"]: item for item in usage.json()["items"]}
        self.assertEqual(summary[knowledge_id]["adopted_count"], 1)

    def test_csv_upload_preview_validates_rows_and_imports_only_valid_items(self) -> None:
        manager_headers = self.headers("13850000001", "manager-test")
        csv_content = (
            "item_type,title,category,content,priority\n"
            "subject,Grade 8 algebra guidance,subject knowledge,Diagnose equation foundations first.,P1\n"
            "subject,Grade 8 algebra guidance,subject knowledge,Duplicate row content.,P1\n"
            "sales,Missing content guidance,objection,,P1\n"
        ).encode("utf-8")
        preview = self.client.post(
            "/api/v1/knowledge/import/file-preview",
            headers=manager_headers,
            files={"file": ("knowledge.csv", csv_content, "text/csv")},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["create_count"], 1)
        self.assertEqual(preview.json()["skip_count"], 1)
        self.assertEqual(preview.json()["invalid_count"], 1)

        applied = self.client.post(
            "/api/v1/knowledge/import/file-apply",
            headers=manager_headers,
            files={"file": ("knowledge.csv", csv_content, "text/csv")},
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()["created"], 1)
        self.assertEqual(applied.json()["skipped"], 2)
        queue = self.client.get(
            f"/api/v1/knowledge/review/queue?batch_id={applied.json()['batch_id']}",
            headers=manager_headers,
        )
        self.assertEqual(len(queue.json()["items"]), 1)
        self.assertEqual(queue.json()["items"][0]["review_status"], "pending_review")

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["类型", "标题", "分类", "正文", "优先级"])
        sheet.append(["学校信息", "Test school information", "学校信息", "Public school information.", "P1"])
        xlsx_buffer = BytesIO()
        workbook.save(xlsx_buffer)
        xlsx_preview = self.client.post(
            "/api/v1/knowledge/import/file-preview",
            headers=manager_headers,
            files={
                "file": (
                    "school.xlsx",
                    xlsx_buffer.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(xlsx_preview.status_code, 200, xlsx_preview.text)
        self.assertEqual(xlsx_preview.json()["create_count"], 1)


if __name__ == "__main__":
    unittest.main()
