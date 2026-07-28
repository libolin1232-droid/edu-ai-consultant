import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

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
from app.services.customer_service import move_customer_to_manager_pool as real_pool_move
from tests.support import create_team_workspace


class UserAdminTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        admin = User(
                    name="Test Admin",
                    mobile="13830000003",
                    role=UserRole.ADMIN,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("admin-test"),
                )
        manager = User(
                    name="Test Manager",
                    mobile="13830000001",
                    role=UserRole.CONSULTANT_MANAGER,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("manager-test"),
                )
        consultant = User(
                    name="Existing Consultant",
                    mobile="13830000000",
                    role=UserRole.CONSULTANT,
                    status=UserStatus.ACTIVE,
                    password_hash=hash_password("consultant-test"),
                )
        create_team_workspace(
            db,
            members=[
                (admin, UserRole.ADMIN),
                (manager, UserRole.CONSULTANT_MANAGER),
                (consultant, UserRole.CONSULTANT),
            ],
            owner=admin,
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

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post("/api/v1/auth/login", json={"mobile": mobile, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_manager_creates_consultant_and_duplicate_binding_is_blocked(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        manager = next(item for item in users if item["mobile"] == "13830000001")
        created = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "New Consultant",
                "mobile": "13830000010",
                "role": "consultant",
                "password": "new-pass-123",
                "supervisor_user_id": manager["user_id"],
                "feishu_open_id": "ou_real_new_consultant",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        created_user = created.json()
        self.assertEqual(created_user["role"], "consultant")

        login = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13830000010", "password": "new-pass-123"},
        )
        self.assertEqual(login.status_code, 200, login.text)

        duplicate = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "Duplicate Binding",
                "mobile": "13830000011",
                "role": "consultant",
                "password": "new-pass-456",
                "supervisor_user_id": manager["user_id"],
                "feishu_open_id": "ou_real_new_consultant",
            },
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

        forbidden_role = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "Unexpected Admin",
                "mobile": "13830000012",
                "role": "admin",
                "password": "new-pass-789",
            },
        )
        self.assertEqual(forbidden_role.status_code, 403, forbidden_role.text)

    def test_deactivation_invalidates_existing_token_and_self_deactivation_is_blocked(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        consultant = next(item for item in users if item["mobile"] == "13830000000")
        manager = next(item for item in users if item["mobile"] == "13830000001")

        deactivated = self.client.patch(
            f"/api/v1/users/{consultant['user_id']}",
            headers=manager_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)
        self.assertEqual(deactivated.json()["status"], "inactive")

        stale_token = self.client.get("/api/v1/users/me", headers=consultant_headers)
        self.assertEqual(stale_token.status_code, 403, stale_token.text)
        new_login = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13830000000", "password": "consultant-test"},
        )
        self.assertEqual(new_login.status_code, 403, new_login.text)

        self_deactivate = self.client.patch(
            f"/api/v1/users/{manager['user_id']}",
            headers=manager_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(self_deactivate.status_code, 422, self_deactivate.text)

    def test_consultant_offboarding_moves_current_work_to_manager_pool(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        manager = next(item for item in users if item["mobile"] == "13830000001")
        consultant = next(item for item in users if item["mobile"] == "13830000000")

        customer = self.client.post(
            "/api/v1/customers",
            headers=consultant_headers,
            json={
                "parent_name": "离职交接家长",
                "student_name": "离职交接学生",
                "student_grade": "初二",
                "intent_subject": "数学",
                "lead_source": "ad_lead",
                "phone": "13930000000",
            },
        )
        self.assertEqual(customer.status_code, 201, customer.text)
        customer_id = customer.json()["customer_id"]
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
                "surface_feedback": "家长希望下周到校。",
                "primary_objection": "need_consideration",
                "communication_summary": "已确认基本需求。",
                "next_action": "安排到访",
                "next_followup_at": (now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(followup.status_code, 201, followup.text)
        appointment = self.client.post(
            "/api/v1/appointments",
            headers=consultant_headers,
            json={
                "customer_id": customer_id,
                "appointment_type": "visit",
                "scheduled_at": (now + timedelta(days=2)).isoformat(),
                "notes": "离职前已预约",
            },
        )
        self.assertEqual(appointment.status_code, 201, appointment.text)
        task = self.client.post(
            "/api/v1/tasks/manual",
            headers=manager_headers,
            json={
                "title": "准备到访资料",
                "priority": "high",
                "due_at": (now + timedelta(days=1)).isoformat(),
                "assigned_to": consultant["user_id"],
                "customer_id": customer_id,
            },
        )
        self.assertEqual(task.status_code, 200, task.text)

        deactivated = self.client.patch(
            f"/api/v1/users/{consultant['user_id']}",
            headers=manager_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)

        handoffs = self.client.get(
            "/api/v1/users/offboarding-handoffs",
            headers=manager_headers,
        )
        self.assertEqual(handoffs.status_code, 200, handoffs.text)
        self.assertEqual(len(handoffs.json()), 1)
        handoff = handoffs.json()[0]
        self.assertEqual(handoff["departed_user_id"], consultant["user_id"])
        self.assertEqual(handoff["receiving_manager_id"], manager["user_id"])
        self.assertEqual(handoff["customer_count"], 1)
        self.assertEqual(handoff["pending_task_count"], 1)
        self.assertEqual(handoff["active_appointment_count"], 1)
        detail = self.client.get(
            f"/api/v1/users/offboarding-handoffs/{handoff['handoff_id']}",
            headers=manager_headers,
        )
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(len(detail.json()["items"]), 1)
        self.assertEqual(detail.json()["items"][0]["customer_id"], customer_id)
        self.assertEqual(
            detail.json()["items"][0]["current_owner_id"],
            manager["user_id"],
        )

        pooled = self.client.get(
            f"/api/v1/customers/{customer_id}",
            headers=manager_headers,
        )
        self.assertEqual(pooled.status_code, 200, pooled.text)
        self.assertEqual(pooled.json()["owner_id"], manager["user_id"])
        self.assertEqual(pooled.json()["pool_manager_id"], manager["user_id"])
        self.assertTrue(pooled.json()["can_edit"])
        self.assertTrue(pooled.json()["can_assign"])

        appointments = self.client.get(
            f"/api/v1/appointments?customer_id={customer_id}",
            headers=manager_headers,
        )
        self.assertEqual(appointments.status_code, 200, appointments.text)
        self.assertEqual(appointments.json()[0]["consultant_id"], manager["user_id"])
        tasks = self.client.get("/api/v1/tasks", headers=manager_headers).json()["items"]
        moved_task = next(
            item
            for item in tasks
            if item.get("customer_id") == customer_id
            and item["task_type"] == "manual_task"
        )
        self.assertEqual(moved_task["assigned_to"], manager["user_id"])

        replacement = self.client.post(
            "/api/v1/users",
            headers=manager_headers,
            json={
                "name": "Replacement Consultant",
                "mobile": "13830000020",
                "role": "consultant",
                "password": "replacement-test",
                "supervisor_user_id": manager["user_id"],
            },
        )
        self.assertEqual(replacement.status_code, 201, replacement.text)
        transferred = self.client.post(
            f"/api/v1/customers/{customer_id}/transfer-owner",
            headers=manager_headers,
            json={
                "to_owner_id": replacement.json()["user_id"],
                "reason": "离职客户重新分配",
            },
        )
        self.assertEqual(transferred.status_code, 200, transferred.text)
        replacement_headers = self.headers("13830000020", "replacement-test")
        reassigned = self.client.get(
            f"/api/v1/customers/{customer_id}",
            headers=replacement_headers,
        )
        self.assertEqual(reassigned.status_code, 200, reassigned.text)
        self.assertEqual(reassigned.json()["owner_id"], replacement.json()["user_id"])

        updated_detail = self.client.get(
            f"/api/v1/users/offboarding-handoffs/{handoff['handoff_id']}",
            headers=manager_headers,
        )
        self.assertEqual(updated_detail.status_code, 200, updated_detail.text)
        updated_item = updated_detail.json()["items"][0]
        self.assertEqual(updated_item["from_owner_id"], consultant["user_id"])
        self.assertEqual(updated_item["receiving_manager_id"], manager["user_id"])
        self.assertEqual(updated_item["current_owner_id"], replacement.json()["user_id"])
        self.assertIsNone(updated_item["current_pool_manager_id"])

        history = self.client.get(
            f"/api/v1/followups?customer_id={customer_id}",
            headers=replacement_headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()[0]["consultant_id"], consultant["user_id"])

    def test_offboarding_rolls_back_the_entire_batch_when_one_customer_fails(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        consultant = next(item for item in users if item["mobile"] == "13830000000")
        customer_ids = []
        for index in range(2):
            created = self.client.post(
                "/api/v1/customers",
                headers=consultant_headers,
                json={
                    "parent_name": f"原子交接家长{index}",
                    "student_grade": "初一",
                    "intent_subject": "英语",
                    "lead_source": "ad_lead",
                    "phone": f"1393000010{index}",
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            customer_ids.append(created.json()["customer_id"])

        calls = 0

        def flaky_pool_move(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("模拟第二位客户交接失败")
            return real_pool_move(*args, **kwargs)

        with patch(
            "app.services.workspace_member_service.move_customer_to_manager_pool",
            side_effect=flaky_pool_move,
        ):
            failed = self.client.patch(
                f"/api/v1/users/{consultant['user_id']}",
                headers=manager_headers,
                json={"status": "inactive"},
            )
        self.assertEqual(failed.status_code, 422, failed.text)

        still_active = self.client.get("/api/v1/users/me", headers=consultant_headers)
        self.assertEqual(still_active.status_code, 200, still_active.text)
        customers = self.client.get("/api/v1/customers", headers=consultant_headers)
        self.assertEqual(customers.status_code, 200, customers.text)
        rows = {item["customer_id"]: item for item in customers.json()}
        self.assertEqual(set(rows), set(customer_ids))
        for customer_id in customer_ids:
            self.assertEqual(rows[customer_id]["owner_id"], consultant["user_id"])
            self.assertIsNone(rows[customer_id]["pool_manager_id"])
        handoffs = self.client.get(
            "/api/v1/users/offboarding-handoffs",
            headers=manager_headers,
        )
        self.assertEqual(handoffs.status_code, 200, handoffs.text)
        self.assertEqual(handoffs.json(), [])

    def test_password_reset_permissions_and_page_contract(self) -> None:
        manager_headers = self.headers("13830000001", "manager-test")
        consultant_headers = self.headers("13830000000", "consultant-test")
        users = self.client.get("/api/v1/users", headers=manager_headers).json()
        consultant = next(item for item in users if item["mobile"] == "13830000000")

        reset = self.client.post(
            f"/api/v1/users/{consultant['user_id']}/reset-password",
            headers=manager_headers,
            json={"new_password": "reset-pass-123"},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(
            self.client.post(
                "/api/v1/auth/login",
                json={"mobile": "13830000000", "password": "reset-pass-123"},
            ).status_code,
            200,
        )

        forbidden_list = self.client.get("/api/v1/users", headers=consultant_headers)
        self.assertEqual(forbidden_list.status_code, 403, forbidden_list.text)
        forbidden_handoffs = self.client.get(
            "/api/v1/users/offboarding-handoffs",
            headers=consultant_headers,
        )
        self.assertEqual(forbidden_handoffs.status_code, 403, forbidden_handoffs.text)

        page = self.client.get("/user-admin")
        handoff_page = self.client.get("/offboarding-handoffs")
        accept_page = self.client.get("/accept-invitation")
        script = self.client.get("/static/user_admin.js")
        handoff_script = self.client.get("/static/offboarding_handoffs.js")
        accept_script = self.client.get("/static/accept_invitation.js")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(handoff_page.status_code, 200)
        self.assertEqual(accept_page.status_code, 200)
        self.assertEqual(script.status_code, 200)
        self.assertEqual(handoff_script.status_code, 200)
        self.assertEqual(accept_script.status_code, 200)
        html = page.content.decode("utf-8")
        handoff_html = handoff_page.content.decode("utf-8")
        accept_html = accept_page.content.decode("utf-8")
        javascript = script.content.decode("utf-8")
        self.assertIn('id="createBtn"', html)
        self.assertIn('id="passwordDialog"', html)
        self.assertIn('id="inviteForm"', html)
        self.assertIn('id="invitationTableBody"', html)
        self.assertIn('id="supervisorDialog"', html)
        self.assertIn('id="userSupervisor"', html)
        self.assertIn('id="ownerTransferSection"', html)
        self.assertIn('id="ownerTransferDialog"', html)
        self.assertIn('id="ownerTransferTarget"', html)
        self.assertIn('id="ownerTransferConfirmName"', html)
        self.assertIn('id="accessDeniedTitle"', html)
        self.assertIn("机构所有者交接", html)
        self.assertIn('href="/offboarding-handoffs"', html)
        self.assertIn("这是高风险操作", html)
        self.assertIn('id="handoffRows"', handoff_html)
        self.assertIn('id="handoffDialog"', handoff_html)
        self.assertIn("接受团队邀请", accept_html)
        self.assertIn('id="previewForm"', accept_html)
        self.assertIn("/reset-password", javascript)
        self.assertIn("/api/v1/users", javascript)
        self.assertIn("/api/v1/workspaces/invitations", javascript)
        self.assertIn("/api/v1/workspaces/owner-transfer", javascript)
        self.assertIn("new_owner_user_id", javascript)
        self.assertIn("confirm_workspace_name", javascript)
        self.assertIn("is_workspace_owner", javascript)
        self.assertIn("ownerTransferCandidates", javascript)
        self.assertIn("/supervisor", javascript)
        self.assertIn("handoffCell", javascript)
        self.assertIn("主管资源池", javascript)
        self.assertIn("/customer-pool?ownership=resource_pool", javascript)
        self.assertIn("接口未返回直属主管", javascript)
        self.assertIn("组织数据加载失败", javascript)
        self.assertIn("账号权限校验已通过", javascript)
        self.assertIn("/api/v1/users/offboarding-handoffs", handoff_script.content.decode("utf-8"))
        self.assertIn("/api/v1/auth/invitation-preview", accept_script.content.decode("utf-8"))
        self.assertIn("/api/v1/auth/accept-invitation", accept_script.content.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
