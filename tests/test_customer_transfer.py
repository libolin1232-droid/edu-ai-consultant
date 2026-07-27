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
from tests.support import create_team_workspace


class CustomerTransferTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()
        manager = User(
            name="Transfer Manager",
            mobile="13871000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        old_owner = User(
            name="Old Consultant",
            mobile="13871000002",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("old-owner-test"),
        )
        new_owner = User(
            name="New Consultant",
            mobile="13871000003",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("new-owner-test"),
        )
        inactive = User(
            name="Inactive Consultant",
            mobile="13871000004",
            role=UserRole.CONSULTANT,
            status=UserStatus.INACTIVE,
            password_hash=hash_password("inactive-test"),
        )
        workspace = create_team_workspace(
            db,
            members=[
                (manager, UserRole.CONSULTANT_MANAGER),
                (old_owner, UserRole.CONSULTANT),
                (new_owner, UserRole.CONSULTANT),
                (inactive, UserRole.CONSULTANT),
            ],
            supervisor=manager,
        )
        db.commit()
        for user in [manager, old_owner, new_owner, inactive]:
            db.refresh(user)
        customer = Customer(
            parent_name="Transfer Parent",
            student_name="Transfer Student",
            student_grade="初二",
            intent_subject="数学",
            lead_source=LeadSource.AD_LEAD,
            phone="13971000000",
            current_stage=CustomerStage.FIRST_CONTACT,
            owner_id=manager.user_id,
            pool_manager_id=manager.user_id,
        )
        assigned_customer = Customer(
            workspace_id=workspace.workspace_id,
            parent_name="Assigned Parent",
            student_grade="初一",
            intent_subject="英语",
            lead_source=LeadSource.AD_LEAD,
            phone="13971000001",
            current_stage=CustomerStage.FIRST_CONTACT,
            owner_id=old_owner.user_id,
        )
        second_pool_customer = Customer(
            workspace_id=workspace.workspace_id,
            parent_name="Second Pool Parent",
            student_grade="初三",
            intent_subject="物理",
            lead_source=LeadSource.AD_LEAD,
            phone="13971000002",
            current_stage=CustomerStage.NEW_LEAD,
            owner_id=manager.user_id,
            pool_manager_id=manager.user_id,
        )
        db.add_all([customer, assigned_customer, second_pool_customer])
        db.commit()
        db.refresh(customer)
        db.refresh(second_pool_customer)
        self.customer_id = str(customer.customer_id)
        self.second_pool_customer_id = str(second_pool_customer.customer_id)
        self.manager_id = str(manager.user_id)
        self.old_owner_id = str(old_owner.user_id)
        self.new_owner_id = str(new_owner.user_id)
        self.inactive_id = str(inactive.user_id)
        self.assigned_customer_id = str(assigned_customer.customer_id)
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

    def test_transfer_keeps_history_and_moves_current_responsibility(self) -> None:
        manager_headers = self.headers("13871000001", "manager-test")
        old_headers = self.headers("13871000002", "old-owner-test")
        new_headers = self.headers("13871000003", "new-owner-test")
        now = datetime.now(timezone.utc)
        followup = self.client.post(
            "/api/v1/followups",
            headers=manager_headers,
            json={
                "customer_id": self.customer_id,
                "followup_time": now.isoformat(),
                "channel": "phone",
                "is_valid_contact": True,
                "invalid_reason": None,
                "stage_at_followup": "invited_wait_visit",
                "surface_feedback": "家长同意到访",
                "primary_objection": "need_consideration",
                "communication_summary": "已约定周末到访",
                "next_action": "准备到访接待",
                "next_followup_at": (now + timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(followup.status_code, 201, followup.text)
        followup_id = followup.json()["followup_id"]
        manual_task = self.client.post(
            "/api/v1/tasks/manual",
            headers=manager_headers,
            json={
                "title": "准备客户到访资料",
                "description": "核对学生情况和接待安排",
                "priority": "medium",
                "due_at": (now + timedelta(days=1)).isoformat(),
                "assigned_to": self.old_owner_id,
                "customer_id": self.customer_id,
            },
        )
        # 主管任务接口仍要求任务指派给咨询师；资源池分配会迁移所有客户未完成任务。
        self.assertEqual(manual_task.status_code, 200, manual_task.text)

        forbidden = self.client.post(
            f"/api/v1/customers/{self.assigned_customer_id}/transfer-owner",
            headers=old_headers,
            json={"to_owner_id": self.new_owner_id, "reason": "自行转交"},
        )
        self.assertEqual(forbidden.status_code, 403, forbidden.text)
        manager_cannot_reclaim = self.client.post(
            f"/api/v1/customers/{self.assigned_customer_id}/transfer-owner",
            headers=manager_headers,
            json={"to_owner_id": self.new_owner_id, "reason": "在职期间收回"},
        )
        self.assertEqual(manager_cannot_reclaim.status_code, 403, manager_cannot_reclaim.text)
        inactive = self.client.post(
            f"/api/v1/customers/{self.customer_id}/transfer-owner",
            headers=manager_headers,
            json={"to_owner_id": self.inactive_id, "reason": "错误目标"},
        )
        self.assertEqual(inactive.status_code, 422, inactive.text)

        transferred = self.client.post(
            f"/api/v1/customers/{self.customer_id}/transfer-owner",
            headers=manager_headers,
            json={"to_owner_id": self.new_owner_id, "reason": "调整客户负责人"},
        )
        self.assertEqual(transferred.status_code, 200, transferred.text)
        self.assertEqual(transferred.json()["from_owner_id"], self.manager_id)
        self.assertEqual(transferred.json()["to_owner_id"], self.new_owner_id)

        self.assertEqual(
            self.client.get(f"/api/v1/customers/{self.customer_id}", headers=old_headers).status_code,
            403,
        )
        customer = self.client.get(f"/api/v1/customers/{self.customer_id}", headers=new_headers)
        self.assertEqual(customer.status_code, 200, customer.text)
        self.assertEqual(customer.json()["owner_id"], self.new_owner_id)
        self.assertIsNone(customer.json()["pool_manager_id"])

        manager_read_only = self.client.patch(
            f"/api/v1/customers/{self.customer_id}",
            headers=manager_headers,
            json={"current_learning_status": "主管不应改写"},
        )
        self.assertEqual(manager_read_only.status_code, 403, manager_read_only.text)

        history = self.client.get(
            f"/api/v1/followups?customer_id={self.customer_id}",
            headers=new_headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual([item["followup_id"] for item in history.json()], [followup_id])
        edit_history = self.client.patch(
            f"/api/v1/followups/{followup_id}",
            headers=new_headers,
            json={"communication_summary": "不应覆盖原咨询师记录"},
        )
        self.assertEqual(edit_history.status_code, 403, edit_history.text)

        appointments = self.client.get(
            f"/api/v1/appointments?customer_id={self.customer_id}",
            headers=new_headers,
        )
        self.assertEqual(appointments.status_code, 200, appointments.text)
        self.assertEqual(len(appointments.json()), 1)
        self.assertEqual(appointments.json()[0]["consultant_id"], self.new_owner_id)

        new_tasks = self.client.get("/api/v1/tasks", headers=new_headers).json()["items"]
        moved_manual = [item for item in new_tasks if item["task_type"] == "manual_task"]
        self.assertEqual(len(moved_manual), 1)
        self.assertEqual(moved_manual[0]["assigned_to"], self.new_owner_id)
        old_tasks = self.client.get("/api/v1/tasks", headers=old_headers).json()["items"]
        self.assertFalse(any(item.get("customer_id") == self.customer_id for item in old_tasks))

    def test_bulk_transfer_is_atomic_and_moves_multiple_pool_customers(self) -> None:
        manager_headers = self.headers("13871000001", "manager-test")
        rejected = self.client.post(
            "/api/v1/customers/actions/bulk-transfer-owner",
            headers=manager_headers,
            json={
                "customer_ids": [self.customer_id, self.assigned_customer_id],
                "to_owner_id": self.new_owner_id,
                "reason": "批量安排接手",
            },
        )
        self.assertEqual(rejected.status_code, 403, rejected.text)
        unchanged = self.client.get(
            f"/api/v1/customers/{self.customer_id}",
            headers=manager_headers,
        )
        self.assertEqual(unchanged.status_code, 200, unchanged.text)
        self.assertEqual(unchanged.json()["owner_id"], self.manager_id)

        transferred = self.client.post(
            "/api/v1/customers/actions/bulk-transfer-owner",
            headers=manager_headers,
            json={
                "customer_ids": [self.customer_id, self.second_pool_customer_id],
                "to_owner_id": self.new_owner_id,
                "reason": "批量安排接手",
            },
        )
        self.assertEqual(transferred.status_code, 200, transferred.text)
        self.assertEqual(transferred.json()["transferred_count"], 2)
        self.assertEqual(
            set(transferred.json()["customer_ids"]),
            {self.customer_id, self.second_pool_customer_id},
        )

        new_owner_headers = self.headers("13871000003", "new-owner-test")
        for customer_id in [self.customer_id, self.second_pool_customer_id]:
            customer = self.client.get(
                f"/api/v1/customers/{customer_id}",
                headers=new_owner_headers,
            )
            self.assertEqual(customer.status_code, 200, customer.text)
            self.assertEqual(customer.json()["owner_id"], self.new_owner_id)
            self.assertIsNone(customer.json()["pool_manager_id"])


if __name__ == "__main__":
    unittest.main()
