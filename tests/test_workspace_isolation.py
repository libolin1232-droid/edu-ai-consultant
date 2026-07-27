import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.db.workspace_scope import (
    ALLOW_GLOBAL_DEFAULT_WRITES,
    set_session_workspace,
)
from app.main import app
from app.models.customer import Customer, CustomerStage, LeadSource
from app.models.followup import CustomerFollowup, FollowupChannel, PrimaryObjection
from app.models.knowledge import (
    KnowledgeItem,
    KnowledgeItemType,
    KnowledgeReviewStatus,
)
from app.models.manual_task import ManualTask, ManualTaskPriority
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import WorkspaceType
from app.services.workspace_service import add_workspace_member, create_workspace


class WorkspaceIsolationTestCase(unittest.TestCase):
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
        user = User(
            name="Multi Workspace User",
            mobile="13890000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("workspace-test"),
        )
        db.add(user)
        db.flush()
        workspace_a = create_workspace(
            db,
            name="机构 A",
            workspace_type=WorkspaceType.TEAM,
        )
        workspace_b = create_workspace(
            db,
            name="个人空间",
            workspace_type=WorkspaceType.PERSONAL,
        )
        add_workspace_member(
            db,
            workspace_id=workspace_a.workspace_id,
            user=user,
            role=UserRole.CONSULTANT,
            is_owner=True,
        )
        add_workspace_member(
            db,
            workspace_id=workspace_b.workspace_id,
            user=user,
            role=UserRole.CONSULTANT,
            is_owner=True,
        )
        db.commit()
        self.user_id = user.user_id
        self.workspace_a_id = workspace_a.workspace_id
        self.workspace_b_id = workspace_b.workspace_id
        db.close()

        customer_a = self._create_customer(
            workspace_id=self.workspace_a_id,
            parent_name="机构客户",
            phone="13990000001",
        )
        self.customer_a_id = str(customer_a.customer_id)
        customer_b = self._create_customer(
            workspace_id=self.workspace_b_id,
            parent_name="个人客户",
            phone="13990000002",
        )
        self._create_followup(
            workspace_id=self.workspace_a_id,
            customer_id=customer_a.customer_id,
            objection=PrimaryObjection.CONSULTANT_NOT_TRUSTED,
        )
        self._create_followup(
            workspace_id=self.workspace_b_id,
            customer_id=customer_b.customer_id,
            objection=PrimaryObjection.PRICE_HIGH,
        )
        self._create_workspace_records(self.workspace_a_id, "A")
        self._create_workspace_records(self.workspace_b_id, "B")
        global_db = self.session_factory()
        global_db.info[ALLOW_GLOBAL_DEFAULT_WRITES] = True
        global_db.add(
            KnowledgeItem(
                item_type=KnowledgeItemType.SALES,
                title="平台默认知识",
                category="default",
                content="所有工作空间只读可见",
                review_status=KnowledgeReviewStatus.PUBLISHED,
                is_active=True,
                is_global_default=True,
            )
        )
        global_db.commit()
        global_db.close()

        session_factory = self.session_factory

        def override_get_db():
            test_db = session_factory()
            try:
                yield test_db
            finally:
                test_db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def _create_customer(
        self,
        *,
        workspace_id,
        parent_name: str,
        phone: str,
    ) -> Customer:
        db = self.session_factory()
        try:
            set_session_workspace(db, workspace_id)
            customer = Customer(
                workspace_id=workspace_id,
                parent_name=parent_name,
                student_grade="初一",
                intent_subject="数学",
                lead_source=LeadSource.AD_LEAD,
                phone=phone,
                owner_id=self.user_id,
            )
            db.add(customer)
            db.commit()
            db.refresh(customer)
            return customer
        finally:
            db.close()

    def _create_workspace_records(self, workspace_id, label: str) -> None:
        db = self.session_factory()
        try:
            set_session_workspace(db, workspace_id)
            db.add_all(
                [
                    KnowledgeItem(
                        item_type=KnowledgeItemType.SALES,
                        title=f"{label} 机构知识",
                        category="workspace",
                        content=f"{label} only",
                        review_status=KnowledgeReviewStatus.PUBLISHED,
                        is_active=True,
                    ),
                    ManualTask(
                        title=f"{label} 机构任务",
                        priority=ManualTaskPriority.MEDIUM,
                        due_at=datetime.now(timezone.utc) + timedelta(days=1),
                        assigned_to=self.user_id,
                        created_by=self.user_id,
                    ),
                ]
            )
            db.commit()
        finally:
            db.close()

    def _create_followup(self, *, workspace_id, customer_id, objection: PrimaryObjection) -> None:
        db = self.session_factory()
        try:
            set_session_workspace(db, workspace_id)
            now = datetime.now(timezone.utc)
            db.add(
                CustomerFollowup(
                    customer_id=customer_id,
                    consultant_id=self.user_id,
                    followup_time=now,
                    channel=FollowupChannel.PHONE,
                    is_valid_contact=True,
                    stage_at_followup=CustomerStage.CONTACTED_WAIT_INVITE,
                    surface_feedback="工作空间隔离测试",
                    primary_objection=objection,
                    communication_summary="只应出现在所属工作空间的经营数据中。",
                    next_action="继续联系",
                    next_followup_at=now + timedelta(days=1),
                )
            )
            db.commit()
        finally:
            db.close()

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _login(self, workspace_id) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={
                "mobile": "13890000000",
                "password": "workspace-test",
                "workspace_id": str(workspace_id),
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_customer_data_is_isolated_and_workspace_can_be_switched(self) -> None:
        workspace_a_headers = self._login(self.workspace_a_id)
        customers_a = self.client.get(
            "/api/v1/customers",
            headers=workspace_a_headers,
        )
        self.assertEqual(customers_a.status_code, 200, customers_a.text)
        self.assertEqual(
            [item["parent_name"] for item in customers_a.json()],
            ["机构客户"],
        )
        overview_a = self.client.get("/api/v1/dashboard/overview", headers=workspace_a_headers)
        self.assertEqual(overview_a.status_code, 200, overview_a.text)
        self.assertEqual(overview_a.json()["total_followups"], 1)
        self.assertEqual(overview_a.json()["trust_risk_count"], 1)

        options = self.client.get(
            "/api/v1/auth/workspaces",
            headers=workspace_a_headers,
        )
        self.assertEqual(options.status_code, 200, options.text)
        self.assertEqual(len(options.json()), 2)
        self.assertEqual(sum(item["is_current"] for item in options.json()), 1)

        switched = self.client.post(
            "/api/v1/auth/switch-workspace",
            headers=workspace_a_headers,
            json={"workspace_id": str(self.workspace_b_id)},
        )
        self.assertEqual(switched.status_code, 200, switched.text)
        workspace_b_headers = {
            "Authorization": f"Bearer {switched.json()['access_token']}"
        }
        customers_b = self.client.get(
            "/api/v1/customers",
            headers=workspace_b_headers,
        )
        self.assertEqual(customers_b.status_code, 200, customers_b.text)
        self.assertEqual(
            [item["parent_name"] for item in customers_b.json()],
            ["个人客户"],
        )
        overview_b = self.client.get("/api/v1/dashboard/overview", headers=workspace_b_headers)
        self.assertEqual(overview_b.status_code, 200, overview_b.text)
        self.assertEqual(overview_b.json()["total_followups"], 1)
        self.assertEqual(overview_b.json()["trust_risk_count"], 0)
        cross_workspace = self.client.get(
            f"/api/v1/customers/{self.customer_a_id}",
            headers=workspace_b_headers,
        )
        self.assertEqual(cross_workspace.status_code, 404, cross_workspace.text)

        db_a = self.session_factory()
        set_session_workspace(db_a, self.workspace_a_id)
        self.assertEqual(
            set(db_a.scalars(select(KnowledgeItem.title)).all()),
            {"A 机构知识", "平台默认知识"},
        )
        self.assertEqual(
            list(db_a.scalars(select(ManualTask.title)).all()),
            ["A 机构任务"],
        )
        db_a.close()

        db_b = self.session_factory()
        set_session_workspace(db_b, self.workspace_b_id)
        self.assertEqual(
            set(db_b.scalars(select(KnowledgeItem.title)).all()),
            {"B 机构知识", "平台默认知识"},
        )
        self.assertEqual(
            list(db_b.scalars(select(ManualTask.title)).all()),
            ["B 机构任务"],
        )
        db_b.close()


if __name__ == "__main__":
    unittest.main()
