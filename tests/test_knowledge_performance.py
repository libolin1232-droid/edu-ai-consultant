import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.conversion import ConversionOutcomeStatus, CustomerConversionOutcome
from app.models.customer import Customer, LeadSource
from app.models.knowledge import KnowledgeItem, KnowledgeItemType
from app.models.knowledge_usage import KnowledgeUsageEvent, KnowledgeUsageEventType
from app.models.user import User, UserRole, UserStatus
from tests.support import create_team_workspace


class KnowledgePerformanceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.session_factory = sessionmaker(bind=self.engine, future=True)
        Base.metadata.create_all(self.engine)
        db = self.session_factory()

        self.manager = User(
            name="Knowledge Manager",
            mobile="13820000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-test"),
        )
        self.consultant = User(
            name="Knowledge Consultant",
            mobile="13820000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        self.other_consultant = User(
            name="No Activity Consultant",
            mobile="13820000002",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("other-test"),
        )
        create_team_workspace(
            db,
            members=[
                (self.manager, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
                (self.other_consultant, UserRole.CONSULTANT),
            ],
            owner=self.manager,
            supervisor=self.manager,
        )
        db.commit()

        self.high_value = KnowledgeItem(
            item_type=KnowledgeItemType.SALES,
            title="High value script",
            category="closing",
            content="High value content",
        )
        self.low_value = KnowledgeItem(
            item_type=KnowledgeItemType.SALES,
            title="Low conversion script",
            category="closing",
            content="Low conversion content",
        )
        db.add_all([self.high_value, self.low_value])
        db.commit()

        customers = []
        for index in range(6):
            customer = Customer(
                parent_name=f"Parent {index}",
                student_grade="Grade 8",
                intent_subject="Math",
                lead_source=LeadSource.AD_LEAD,
                phone=f"1392000000{index}",
                owner_id=self.consultant.user_id,
            )
            db.add(customer)
            customers.append(customer)
        db.commit()

        for customer in customers[:3]:
            db.add(
                KnowledgeUsageEvent(
                    knowledge_id=self.low_value.knowledge_id,
                    event_type=KnowledgeUsageEventType.ADOPTED,
                    customer_id=customer.customer_id,
                    recorded_by=self.consultant.user_id,
                )
            )
            db.add(
                CustomerConversionOutcome(
                    customer_id=customer.customer_id,
                    status=ConversionOutcomeStatus.LOST,
                    loss_reason="No conversion",
                    recorded_by=self.consultant.user_id,
                )
            )
        for index, customer in enumerate(customers[3:]):
            db.add(
                KnowledgeUsageEvent(
                    knowledge_id=self.high_value.knowledge_id,
                    event_type=KnowledgeUsageEventType.ADOPTED,
                    customer_id=customer.customer_id,
                    recorded_by=self.consultant.user_id,
                )
            )
            db.add(
                CustomerConversionOutcome(
                    customer_id=customer.customer_id,
                    status=ConversionOutcomeStatus.WON if index < 2 else ConversionOutcomeStatus.LOST,
                    course_name="Math course" if index < 2 else None,
                    loss_reason=None if index < 2 else "No conversion",
                    recorded_by=self.consultant.user_id,
                )
            )
        for item in [self.high_value, self.low_value]:
            db.add(
                KnowledgeUsageEvent(
                    knowledge_id=item.knowledge_id,
                    event_type=KnowledgeUsageEventType.COPIED,
                    recorded_by=self.consultant.user_id,
                )
            )
        db.commit()

        self.consultant_id = str(self.consultant.user_id)
        self.other_consultant_id = str(self.other_consultant.user_id)
        self.low_value_id = str(self.low_value.knowledge_id)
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

    def auth_headers(self, mobile: str, password: str) -> dict[str, str]:
        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": mobile, "password": password},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_team_and_personal_adoption_scope(self) -> None:
        manager_headers = self.auth_headers("13820000001", "manager-test")
        consultant_headers = self.auth_headers("13820000000", "consultant-test")

        team = self.client.get(
            "/api/v1/knowledge/consultant-performance?period=all",
            headers=manager_headers,
        )
        self.assertEqual(team.status_code, 200, team.text)
        body = team.json()
        self.assertEqual(body["total_events"], 8)
        self.assertEqual(body["adopted_events"], 6)
        self.assertEqual(body["adoption_rate"], 0.75)
        self.assertEqual(len(body["items"]), 2)

        personal = self.client.get(
            "/api/v1/knowledge/consultant-performance?period=all",
            headers=consultant_headers,
        )
        self.assertEqual(personal.status_code, 200, personal.text)
        self.assertEqual(len(personal.json()["items"]), 1)
        self.assertEqual(personal.json()["items"][0]["consultant_id"], self.consultant_id)

        forbidden = self.client.get(
            f"/api/v1/knowledge/consultant-performance?consultant_id={self.other_consultant_id}",
            headers=consultant_headers,
        )
        self.assertEqual(forbidden.status_code, 403, forbidden.text)

    def test_value_labels_and_manual_cleanup(self) -> None:
        manager_headers = self.auth_headers("13820000001", "manager-test")
        response = self.client.get(
            "/api/v1/knowledge/effectiveness?period=all&min_sample_size=3",
            headers=manager_headers,
        )
        self.assertEqual(response.status_code, 200, response.text)
        labels = {item["title"]: item["performance_label"] for item in response.json()["items"]}
        self.assertEqual(labels["High value script"], "high_value")
        self.assertEqual(labels["Low conversion script"], "high_adoption_low_conversion")

        disabled = self.client.patch(
            f"/api/v1/knowledge/{self.low_value_id}",
            headers=manager_headers,
            json={"is_active": False},
        )
        self.assertEqual(disabled.status_code, 200, disabled.text)
        self.assertFalse(disabled.json()["is_active"])

        history = self.client.get(
            "/api/v1/knowledge/effectiveness?period=all&min_sample_size=3",
            headers=manager_headers,
        )
        low_item = next(item for item in history.json()["items"] if item["knowledge_id"] == self.low_value_id)
        self.assertFalse(low_item["is_active"])
        self.assertEqual(low_item["performance_label"], "high_adoption_low_conversion")

    def test_knowledge_performance_page_contracts(self) -> None:
        pages = {
            "/demo": [b"personalKnowledgeSummary"],
            "/manager-dashboard": [b"consultantKnowledgePerformance", b"knowledgeValueRanking"],
            "/knowledge-admin": [b"cleanupKnowledgeList", b"knowledgeEffectivenessPanel"],
        }
        for path, markers in pages.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                for marker in markers:
                    self.assertIn(marker, response.content)


if __name__ == "__main__":
    unittest.main()
