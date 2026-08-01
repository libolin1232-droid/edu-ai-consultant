import unittest
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.config import settings
from app.core.security import hash_password
from app.db.base_class import Base
from app.db.workspace_scope import set_session_workspace
from app.main import app
from app.models.conversion import ConversionOutcomeStatus, CustomerConversionOutcome
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole, UserStatus
from app.services.ai_model_service import ModelGatewayResponse
from app.services.ai_service import generate_followup_suggestion
from tests.support import create_team_workspace


class CountingSuggestionGateway:
    enabled = True
    provider = "test-provider"
    model_name = "test-model"

    def __init__(self, token_input: int = 80, token_output: int = 20) -> None:
        self.calls = 0
        self.token_input = token_input
        self.token_output = token_output

    def generate(self, payload, timeout_seconds):
        self.calls += 1
        return ModelGatewayResponse(
            output={
                "strategy_direction": "先确认真实顾虑。",
                "recommended_script": "我们先确认您目前最需要解决的问题。",
                "confidence_feedback": "信息完整，可以继续推进。",
            },
            token_input=self.token_input,
            token_output=self.token_output,
        )


class WorkflowConsistencyTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.original_ai_model_provider = settings.ai_model_provider
        self.original_ai_usage_limits = (
            settings.ai_model_retry_cooldown_seconds,
            settings.ai_model_daily_request_limit,
            settings.ai_model_daily_token_limit,
        )
        settings.ai_model_provider = "disabled"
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
        workspace = create_team_workspace(
            db,
            members=[(consultant, UserRole.CONSULTANT)],
            owner=consultant,
        )
        self.workspace_id = workspace.workspace_id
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
        settings.ai_model_provider = self.original_ai_model_provider
        (
            settings.ai_model_retry_cooldown_seconds,
            settings.ai_model_daily_request_limit,
            settings.ai_model_daily_token_limit,
        ) = self.original_ai_usage_limits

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

    def prepare_model_ready_followup(self) -> CustomerFollowup:
        followup = self.create_valid_followup()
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
        db = self.session_factory()
        try:
            return db.get(CustomerFollowup, UUID(followup["followup_id"]))
        finally:
            db.close()

    def test_custom_objection_is_saved_with_specific_context(self) -> None:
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
                "stage_at_followup": "contacted_wait_invite",
                "surface_feedback": "家长有特殊顾虑。",
                "primary_objection": "other",
                "guessed_real_reason": "需要先和孩子的班主任确认时间",
                "communication_summary": "家长愿意继续沟通，但需要先确认校内安排。",
                "next_action": "两天后确认时间",
                "next_followup_at": (now + timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["primary_objection"], "other")
        self.assertEqual(response.json()["guessed_real_reason"], "需要先和孩子的班主任确认时间")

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

    def test_ai_suggestion_feedback_is_updatable_and_included_in_performance(self) -> None:
        followup = self.create_valid_followup()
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
        suggestion_url = f"/api/v1/ai/followups/{followup['followup_id']}/suggestions"
        suggestion = self.client.post(suggestion_url, headers=self.headers)
        self.assertEqual(suggestion.status_code, 201, suggestion.text)
        suggestion_id = suggestion.json()["suggestion_id"]

        adopted = self.client.put(
            f"/api/v1/ai/suggestions/{suggestion_id}/feedback",
            headers=self.headers,
            json={"decision": "adopted"},
        )
        self.assertEqual(adopted.status_code, 200, adopted.text)
        feedback_id = adopted.json()["feedback_id"]

        changed = self.client.put(
            f"/api/v1/ai/suggestions/{suggestion_id}/feedback",
            headers=self.headers,
            json={"decision": "not_applicable", "reason": "当前时间安排不匹配"},
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["feedback_id"], feedback_id)
        self.assertEqual(changed.json()["decision"], "not_applicable")

        suggestions = self.client.get(suggestion_url, headers=self.headers)
        self.assertEqual(
            suggestions.json()[0]["feedback"]["decision"],
            "not_applicable",
        )
        performance = self.client.get(
            "/api/v1/ai/performance?days=30",
            headers=self.headers,
        )
        self.assertEqual(performance.status_code, 200, performance.text)
        body = performance.json()
        self.assertEqual(body["scope"], "personal")
        self.assertEqual(body["suggestion_count"], 1)
        self.assertEqual(body["rule_only_count"], 1)
        self.assertEqual(body["feedback_count"], 1)
        self.assertEqual(body["adopted_count"], 0)
        self.assertEqual(body["not_applicable_count"], 1)
        self.assertEqual(body["feedback_coverage_rate"], 1)
        self.assertEqual(body["adoption_rate"], 0)

        invalid_period = self.client.get(
            "/api/v1/ai/performance?days=14",
            headers=self.headers,
        )
        self.assertEqual(invalid_period.status_code, 422, invalid_period.text)

        script = self.client.get("/static/followup_workbench.js")
        self.assertIn("采纳本次建议", script.text)
        self.assertIn("本次不适用", script.text)

    def test_ai_daily_request_limit_falls_back_without_extra_model_call(self) -> None:
        followup = self.prepare_model_ready_followup()
        settings.ai_model_retry_cooldown_seconds = 0
        settings.ai_model_daily_request_limit = 1
        settings.ai_model_daily_token_limit = 100000
        gateway = CountingSuggestionGateway()
        db = self.session_factory()
        try:
            first = generate_followup_suggestion(db, followup, model_gateway=gateway)
            first_model_enhanced = first.raw_json["model_enhanced"]
            second = generate_followup_suggestion(db, followup, model_gateway=gateway)
            second_fallback_reason = second.raw_json["model_fallback_reason"]
        finally:
            db.close()

        self.assertTrue(first_model_enhanced)
        self.assertEqual(second_fallback_reason, "daily_request_limit")
        self.assertEqual(gateway.calls, 1)

    def test_ai_daily_token_limit_falls_back_after_recorded_usage(self) -> None:
        followup = self.prepare_model_ready_followup()
        settings.ai_model_retry_cooldown_seconds = 0
        settings.ai_model_daily_request_limit = 10
        settings.ai_model_daily_token_limit = 50
        gateway = CountingSuggestionGateway(token_input=80, token_output=20)
        db = self.session_factory()
        try:
            generate_followup_suggestion(db, followup, model_gateway=gateway)
            blocked = generate_followup_suggestion(db, followup, model_gateway=gateway)
        finally:
            db.close()

        self.assertEqual(blocked.raw_json["model_fallback_reason"], "daily_token_limit")
        self.assertEqual(blocked.raw_json["model_usage_guard"]["token_count"], 100)
        self.assertEqual(gateway.calls, 1)

    def test_ai_retry_cooldown_blocks_rapid_duplicate_generation(self) -> None:
        followup = self.prepare_model_ready_followup()
        settings.ai_model_retry_cooldown_seconds = 60
        settings.ai_model_daily_request_limit = 10
        settings.ai_model_daily_token_limit = 100000
        gateway = CountingSuggestionGateway()
        db = self.session_factory()
        try:
            generate_followup_suggestion(db, followup, model_gateway=gateway)
            blocked = generate_followup_suggestion(db, followup, model_gateway=gateway)
        finally:
            db.close()

        self.assertEqual(blocked.raw_json["model_fallback_reason"], "retry_cooldown")
        self.assertEqual(gateway.calls, 1)

    def test_daily_task_requires_followup_evidence_before_resolution(self) -> None:
        tasks = self.client.get("/api/v1/tasks", headers=self.headers)
        self.assertEqual(tasks.status_code, 200, tasks.text)
        first_touch = next(item for item in tasks.json()["items"] if item["task_type"] == "first_touch")

        priorities = self.client.get("/api/v1/followups/today-priorities", headers=self.headers)
        self.assertIn(first_touch["task_id"], {item["task_id"] for item in priorities.json()})

        blocked = self.client.post(
            f"/api/v1/tasks/{first_touch['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "已完成首次联系"},
        )
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertIn("保存对应客户跟进", blocked.text)
        still_visible = self.client.get("/api/v1/followups/today-priorities", headers=self.headers)
        self.assertIn(first_touch["task_id"], {item["task_id"] for item in still_visible.json()})

        self.create_valid_followup()
        resolved = self.client.post(
            f"/api/v1/tasks/{first_touch['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "跟进保存后登记完成"},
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

        blocked = self.client.post(
            f"/api/v1/tasks/{weekly[0]['task_id']}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "仅填写备注"},
        )
        self.assertEqual(blocked.status_code, 422, blocked.text)
        self.assertIn("保存本周客户维护跟进", blocked.text)

        self.create_valid_followup(stage="won")
        tasks_after = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        self.assertFalse(any(item["task_type"] == "weekly_maintenance" for item in tasks_after))
        customer = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=self.headers)
        self.assertEqual(customer.json()["current_stage"], "won")

    def test_future_pause_suppresses_old_tasks_and_requires_resume_date(self) -> None:
        missing_date = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={"status": "paused"},
        )
        self.assertEqual(missing_date.status_code, 422, missing_date.text)

        resume_date = (datetime.now(timezone.utc) + timedelta(days=14)).date().isoformat()
        paused = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={"status": "paused", "pause_until": resume_date, "notes": "等待家长考试后再联系"},
        )
        self.assertEqual(paused.status_code, 200, paused.text)

        tasks = self.client.get("/api/v1/tasks", headers=self.headers)
        customer_tasks = [
            item
            for item in tasks.json()["items"]
            if item.get("customer_id") == self.customer_id
        ]
        self.assertEqual(customer_tasks, [])
        priorities = self.client.get("/api/v1/followups/today-priorities", headers=self.headers)
        self.assertNotIn(self.customer_id, {item["customer_id"] for item in priorities.json()})

    def test_legacy_pause_without_date_remains_readable_and_becomes_high_priority(self) -> None:
        db = self.session_factory()
        set_session_workspace(db, self.workspace_id)
        customer = db.get(Customer, UUID(self.customer_id))
        customer.current_stage = CustomerStage.PAUSED
        db.add(customer)
        db.add(
            CustomerConversionOutcome(
                customer_id=customer.customer_id,
                recorded_by=self.consultant_id,
                status=ConversionOutcomeStatus.PAUSED,
                pause_until=None,
            )
        )
        db.commit()
        db.close()

        outcome = self.client.get(f"/api/v1/customers/{self.customer_id}/outcome", headers=self.headers)
        self.assertEqual(outcome.status_code, 200, outcome.text)
        self.assertIsNone(outcome.json()["pause_until"])
        tasks = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        pause_tasks = [item for item in tasks if item["task_type"] == "pause_reactivation"]
        self.assertEqual(len(pause_tasks), 1)
        self.assertEqual(pause_tasks[0]["priority"], "high")
        self.assertTrue(pause_tasks[0]["is_overdue"])

    def test_due_pause_waits_through_invalid_contact_and_closes_after_valid_contact(self) -> None:
        resume_date = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
        paused = self.client.put(
            f"/api/v1/customers/{self.customer_id}/outcome",
            headers=self.headers,
            json={"status": "paused", "pause_until": resume_date},
        )
        self.assertEqual(paused.status_code, 200, paused.text)

        tasks = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        pause_tasks = [item for item in tasks if item["task_type"] == "pause_reactivation"]
        self.assertEqual(len(pause_tasks), 1)
        pause_task_id = pause_tasks[0]["task_id"]
        direct_resolve = self.client.post(
            f"/api/v1/tasks/{pause_task_id}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "尚未实际联系"},
        )
        self.assertEqual(direct_resolve.status_code, 422, direct_resolve.text)
        self.assertIn("完成一次有效跟进", direct_resolve.text)
        priorities = self.client.get("/api/v1/followups/today-priorities", headers=self.headers).json()
        self.assertIn(pause_task_id, {item["task_id"] for item in priorities})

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
                "stage_at_followup": "paused",
                "surface_feedback": "电话未接通",
                "primary_objection": "insufficient_information",
                "next_action": "明日再次联系",
                "next_followup_at": (now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid.status_code, 201, invalid.text)
        still_paused = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=self.headers)
        self.assertEqual(still_paused.json()["current_stage"], "paused")
        remaining = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        self.assertIn(pause_task_id, {item["task_id"] for item in remaining})

        self.create_valid_followup(stage="first_contact")
        resumed = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=self.headers)
        self.assertEqual(resumed.json()["current_stage"], "first_contact")
        outcome = self.client.get(f"/api/v1/customers/{self.customer_id}/outcome", headers=self.headers)
        self.assertIsNone(outcome.json())
        after = self.client.get("/api/v1/tasks", headers=self.headers).json()["items"]
        self.assertNotIn(pause_task_id, {item["task_id"] for item in after})

        resolved = self.client.post(
            f"/api/v1/tasks/{pause_task_id}/resolve",
            headers=self.headers,
            json={"status": "resolved", "notes": "已恢复有效沟通"},
        )
        self.assertEqual(resolved.status_code, 200, resolved.text)
        self.assertEqual(resolved.json()["task_type"], "pause_reactivation")

    def test_page_contracts_expose_switching_editing_and_correct_calendar_actions(self) -> None:
        detail_html = self.client.get("/customer-detail").content.decode("utf-8")
        workbench_html = self.client.get("/followup-workbench").content.decode("utf-8")
        calendar_html = self.client.get("/followup-calendar").content.decode("utf-8")
        dashboard_html = self.client.get("/demo").content.decode("utf-8")
        calendar_js = self.client.get("/static/followup_calendar.js").content.decode("utf-8")
        customer_pool_html = self.client.get("/customer-pool").content.decode("utf-8")
        customer_pool_js = self.client.get("/static/customer_pool.js").content.decode("utf-8")
        role_navigation_js = self.client.get("/static/role_navigation.js").content.decode("utf-8")

        self.assertIn('id="customerList"', detail_html)
        self.assertIn('id="customerSearch"', detail_html)
        self.assertIn('id="profileCourseType"', detail_html)
        self.assertIn('id="customerSwitcher"', workbench_html)
        self.assertIn('id="editProfileLink"', workbench_html)
        self.assertIn('id="generateLatestSuggestionBtn"', workbench_html)
        self.assertIn('id="openReactivationBtn"', detail_html)
        self.assertIn('id="reactivationDialog"', detail_html)
        self.assertIn('id="outcomeFormError"', detail_html)
        self.assertIn('id="outcomeForm" method="dialog" novalidate', detail_html)
        self.assertIn('id="appointmentResultActions"', calendar_html)
        self.assertIn('id="modalReadonlyNotice"', calendar_html)
        self.assertIn('id="appointmentHistory"', calendar_html)
        self.assertIn('id="followupSaveStatus"', dashboard_html)
        self.assertIn('id="homeInsight"', dashboard_html)
        self.assertIn('id="nextFollowupAtField"', dashboard_html)
        self.assertIn("仅在已约定到访、试听或测评时间时填写", dashboard_html)
        self.assertIn("尚未形成正式邀约时填写", dashboard_html)
        self.assertIn("其他抗拒点说明", dashboard_html)
        self.assertIn("AppWorkspaceNav", dashboard_html + role_navigation_js)
        self.assertIn("/api/v1/auth/workspaces", role_navigation_js)
        self.assertIn("/api/v1/auth/switch-workspace", role_navigation_js)
        self.assertIn("globalWorkspaceSelect", role_navigation_js)
        self.assertIn("当前工作空间", role_navigation_js)
        self.assertIn('id="ownershipFilter"', customer_pool_html)
        self.assertIn('id="assignDialog"', customer_pool_html)
        self.assertIn('id="batchAssignBar"', customer_pool_html)
        self.assertIn('id="selectVisibleCustomers"', customer_pool_html)
        self.assertIn("主管资源池", customer_pool_js)
        self.assertIn("can_assign", customer_pool_js)
        self.assertIn("can_edit", customer_pool_js)
        self.assertIn("管理角色只能查看", customer_pool_js)
        self.assertIn("/transfer-owner", customer_pool_js)
        self.assertIn("/actions/bulk-transfer-owner", customer_pool_js)
        self.assertIn("selectedCustomerIds", customer_pool_js)
        self.assertIn("提交首次跟进", dashboard_html)
        self.assertEqual(workbench_html.count("根据最新资料生成通话建议"), 1)
        self.assertIn("正式邀约时间", workbench_html)
        self.assertIn("还没有正式约定时间时填写", workbench_html)
        self.assertIn("其他抗拒点说明", workbench_html)
        self.assertIn("邀约日历", calendar_html)
        self.assertIn("仅统计正式邀约", calendar_html)
        self.assertIn("state.appointments.map(normalizeAppointment)", calendar_js)
        self.assertIn("appointmentRecoveryTaskId", calendar_js)
        self.assertIn("/history", calendar_js)
        self.assertIn("state.modalBusy", calendar_js)
        self.assertIn("document.body.classList.add(\"modal-open\")", calendar_js)
        self.assertNotIn('/api/v1/followups', calendar_js)
        self.assertNotIn('/api/v1/tasks', calendar_js)
        self.assertNotIn("normalizeFollowup", calendar_js)
        self.assertNotIn("normalizeManualTask", calendar_js)
        self.assertNotIn("这是旧跟进日程", calendar_js)
        detail_js = self.client.get("/static/customer_detail.js").content.decode("utf-8")
        workbench_js = self.client.get("/static/followup_workbench.js").content.decode("utf-8")
        task_center_js = self.client.get("/static/task_center.js").content.decode("utf-8")
        task_center_html = self.client.get("/task-center").content.decode("utf-8")
        dashboard_js = self.client.get("/static/dashboard.js").content.decode("utf-8")
        manager_dashboard_js = self.client.get("/static/manager_dashboard.js").content.decode("utf-8")
        calendar_css = self.client.get("/static/followup_calendar.css").content.decode("utf-8")
        detail_css = self.client.get("/static/customer_detail.css").content.decode("utf-8")
        self.assertIn('$("pauseUntil").required = status === "paused"', detail_js)
        self.assertIn("readonlyReason", detail_js)
        self.assertIn("state.customer.can_edit", detail_js)
        self.assertIn("customer.can_assign === true", detail_js)
        self.assertIn("readonlyReason", workbench_js)
        self.assertIn("state.customer?.can_edit", workbench_js)
        self.assertIn("管理角色只能查看画像、历史和建议", workbench_js)
        self.assertIn("readonlyReason(customer)", calendar_js)
        self.assertIn("建议恢复日期", detail_js)
        self.assertIn('$("outcomeFormError").textContent = "登记暂缓结果时，请选择建议恢复日期。"', detail_js)
        self.assertIn('["manual_task", "appointment_recovery"].includes(item.task_type)', task_center_js)
        self.assertIn('item.task_type === "close_quote"', task_center_js)
        self.assertIn("登记客户结果", task_center_js)
        self.assertIn('id="taskActionDialog"', task_center_html)
        self.assertIn('id="taskActionNotes"', task_center_html)
        self.assertIn("openTaskActionDialog", task_center_js)
        self.assertNotIn("window.prompt", task_center_js)
        self.assertIn('selectedTask.task_type === "manual_task"', dashboard_js)
        self.assertIn('selectedTask.task_type === "close_quote"', dashboard_js)
        self.assertIn('class="today-task-summary"', dashboard_js)
        self.assertIn("state.customerCreationFollowupSaved = true", dashboard_js)
        self.assertIn('value="contacted_wait_trial"', dashboard_html)
        self.assertIn('id="appointmentAtField"', dashboard_html)
        self.assertIn('classList.toggle("hidden", scheduleMode)', dashboard_js)
        self.assertIn('$("appointmentAt").value = ""', dashboard_js)
        self.assertIn("homeInsight", dashboard_js)
        self.assertIn("is-risk", dashboard_js)
        self.assertIn('value="other"', dashboard_html)
        self.assertIn('$("createCustomerBtn").disabled = false', dashboard_js)
        self.assertIn("系统不会自动切换到下一位", dashboard_js)
        self.assertIn('state.selectedFollowupId = selectedFollowup?.followup_id || ""', dashboard_js)
        self.assertNotIn("state.selectedCustomerId = selectedTask.customer_id", dashboard_js)
        self.assertIn("appointmentChanges", detail_js)
        self.assertIn("appointment-status-flow", detail_js)
        self.assertIn("→", detail_js)
        self.assertIn("/history", detail_js)
        self.assertIn("overscroll-behavior: contain", calendar_css)
        self.assertIn("max-height: calc(100dvh", calendar_css)
        self.assertIn(".appointment-status-flow", detail_css)
        self.assertNotIn("refreshKnowledgeBtn", workbench_js)
        self.assertIn("const taskTotal = state.taskCenter?.total ?? tasks.length", dashboard_js)
        self.assertNotIn(".slice(0, 10)", dashboard_js)
        for data_quality_script in [dashboard_js, manager_dashboard_js]:
            self.assertIn(
                "href: `/followup-workbench?customerId=${issue.customer_id}`",
                data_quality_script,
            )
            self.assertIn('label: "进入跟进修复"', data_quality_script)
            self.assertNotIn('label: "核对跟进记录"', data_quality_script)
        for script_path in [
            "/static/dashboard.js",
            "/static/task_center.js",
            "/static/manager_dashboard.js",
        ]:
            task_script = self.client.get(script_path).content.decode("utf-8")
            self.assertIn('pause_reactivation: "暂缓恢复"', task_script)
            self.assertIn('schedule_trial: "安排试听"', task_script)


if __name__ == "__main__":
    unittest.main()
