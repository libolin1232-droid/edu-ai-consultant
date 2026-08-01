import hashlib
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.base  # noqa: F401
from app.api.deps import get_db
from app.core.security import hash_password
from app.db.base_class import Base
from app.main import app
from app.models.system import OperationAuditLog
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    InvitationStatus,
    MembershipStatus,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceType,
)
from app.services.workspace_service import create_personal_workspace
from tests.support import create_team_workspace


class WorkspaceMembershipLifecycleTestCase(unittest.TestCase):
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
        self.admin = User(
            name="机构所有者",
            mobile="13850000000",
            role=UserRole.ADMIN,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("admin-test"),
        )
        self.manager_a = User(
            name="一组主管",
            mobile="13850000001",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-a-test"),
        )
        self.manager_b = User(
            name="二组主管",
            mobile="13850000002",
            role=UserRole.CONSULTANT_MANAGER,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("manager-b-test"),
        )
        self.consultant = User(
            name="在职咨询师",
            mobile="13850000003",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("consultant-test"),
        )
        self.team = create_team_workspace(
            db,
            members=[
                (self.admin, UserRole.ADMIN),
                (self.manager_a, UserRole.CONSULTANT_MANAGER),
                (self.manager_b, UserRole.CONSULTANT_MANAGER),
                (self.consultant, UserRole.CONSULTANT),
            ],
            owner=self.admin,
            supervisor=self.manager_a,
        )
        self.outsider = User(
            name="个人使用者",
            mobile="13850000004",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("outsider-test"),
        )
        db.add(self.outsider)
        db.flush()
        self.personal, _ = create_personal_workspace(
            db,
            user=self.outsider,
        )
        self.admin_id = self.admin.user_id
        self.manager_a_id = self.manager_a.user_id
        self.manager_b_id = self.manager_b.user_id
        self.consultant_id = self.consultant.user_id
        self.outsider_id = self.outsider.user_id
        self.team_id = self.team.workspace_id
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

    def test_first_login_creates_personal_workspace_for_orphan_account(self) -> None:
        db = self.session_factory()
        orphan = User(
            name="首次使用者",
            mobile="13850000030",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("first-login-test"),
        )
        db.add(orphan)
        db.commit()
        orphan_id = orphan.user_id
        db.close()

        response = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13850000030", "password": "first-login-test"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        user = response.json()["user"]
        self.assertEqual(user["workspace_type"], "personal")
        self.assertEqual(user["role"], "consultant")
        self.assertTrue(user["is_workspace_owner"])

        db = self.session_factory()
        memberships = list(
            db.scalars(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.user_id == orphan_id,
                )
            ).all()
        )
        self.assertEqual(len(memberships), 1)
        workspace = db.get(Workspace, memberships[0].workspace_id)
        self.assertEqual(workspace.workspace_type, WorkspaceType.PERSONAL)
        audit = db.scalar(
            select(OperationAuditLog).where(
                OperationAuditLog.action == "workspace.personal_create",
                OperationAuditLog.actor_id == orphan_id,
            )
        )
        self.assertIsNotNone(audit)
        db.close()

        repeated = self.client.post(
            "/api/v1/auth/login",
            json={"mobile": "13850000030", "password": "first-login-test"},
        )
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(
            repeated.json()["user"]["workspace_id"],
            user["workspace_id"],
        )

    def test_explicit_unknown_workspace_does_not_create_personal_workspace(self) -> None:
        db = self.session_factory()
        orphan = User(
            name="指定空间使用者",
            mobile="13850000031",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("wrong-workspace-test"),
        )
        db.add(orphan)
        db.commit()
        orphan_id = orphan.user_id
        db.close()

        response = self.client.post(
            "/api/v1/auth/login",
            json={
                "mobile": "13850000031",
                "password": "wrong-workspace-test",
                "workspace_id": str(self.team_id),
            },
        )
        self.assertEqual(response.status_code, 403, response.text)

        db = self.session_factory()
        membership = db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.user_id == orphan_id,
            )
        )
        self.assertIsNone(membership)
        db.close()

    def test_inactive_membership_history_does_not_open_a_new_personal_workspace(self) -> None:
        db = self.session_factory()
        former_member = User(
            name="已退出空间使用者",
            mobile="13850000032",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("inactive-membership-test"),
        )
        db.add(former_member)
        db.flush()
        _, membership = create_personal_workspace(db, user=former_member)
        membership.status = MembershipStatus.INACTIVE
        db.commit()
        former_member_id = former_member.user_id
        db.close()

        response = self.client.post(
            "/api/v1/auth/login",
            json={
                "mobile": "13850000032",
                "password": "inactive-membership-test",
            },
        )
        self.assertEqual(response.status_code, 403, response.text)

        db = self.session_factory()
        memberships = list(
            db.scalars(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.user_id == former_member_id,
                )
            ).all()
        )
        self.assertEqual(len(memberships), 1)
        self.assertEqual(memberships[0].status, MembershipStatus.INACTIVE)
        db.close()

    def test_new_user_accepts_one_time_consultant_invitation(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")
        created = self.client.post(
            "/api/v1/workspaces/invitations",
            headers=admin_headers,
            json={
                "mobile": "13850000010",
                "role": "consultant",
                "supervisor_user_id": str(self.manager_a_id),
                "expires_in_days": 7,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        invite_token = created.json()["invite_token"]

        preview = self.client.post(
            "/api/v1/auth/invitation-preview",
            json={"invite_token": invite_token},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["workspace_name"], "测试机构")
        self.assertEqual(preview.json()["masked_mobile"], "138****0010")
        self.assertFalse(preview.json()["existing_account"])

        db = self.session_factory()
        invitation = db.scalar(select(WorkspaceInvitation))
        self.assertIsNotNone(invitation)
        self.assertNotEqual(invitation.token_hash, invite_token)
        self.assertEqual(
            invitation.token_hash,
            hashlib.sha256(invite_token.encode("utf-8")).hexdigest(),
        )
        db.close()

        accepted = self.client.post(
            "/api/v1/auth/accept-invitation",
            json={
                "invite_token": invite_token,
                "name": "新咨询师",
                "password": "new-user-test",
            },
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["user"]["workspace_id"], str(self.team_id))
        self.assertEqual(accepted.json()["user"]["role"], "consultant")

        repeated = self.client.post(
            "/api/v1/auth/accept-invitation",
            json={
                "invite_token": invite_token,
                "name": "新咨询师",
                "password": "new-user-test",
            },
        )
        self.assertEqual(repeated.status_code, 409, repeated.text)

        db = self.session_factory()
        invitation = db.scalar(select(WorkspaceInvitation))
        self.assertEqual(invitation.status, InvitationStatus.ACCEPTED)
        audit_actions = set(db.scalars(select(OperationAuditLog.action)).all())
        self.assertIn("workspace.invitation_create", audit_actions)
        self.assertIn("workspace.invitation_accept", audit_actions)
        db.close()

    def test_existing_personal_user_joins_team_with_original_password(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")
        created = self.client.post(
            "/api/v1/workspaces/invitations",
            headers=admin_headers,
            json={
                "mobile": "13850000004",
                "role": "consultant",
                "supervisor_user_id": str(self.manager_b_id),
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        invite_token = created.json()["invite_token"]

        wrong_password = self.client.post(
            "/api/v1/auth/accept-invitation",
            json={
                "invite_token": invite_token,
                "password": "wrong-password",
            },
        )
        self.assertEqual(wrong_password.status_code, 401, wrong_password.text)

        accepted = self.client.post(
            "/api/v1/auth/accept-invitation",
            json={
                "invite_token": invite_token,
                "password": "outsider-test",
            },
        )
        self.assertEqual(accepted.status_code, 200, accepted.text)
        token = accepted.json()["access_token"]
        workspaces = self.client.get(
            "/api/v1/auth/workspaces",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(workspaces.status_code, 200, workspaces.text)
        self.assertEqual(len(workspaces.json()), 2)
        self.assertEqual(
            {item["workspace_type"] for item in workspaces.json()},
            {"personal", "team"},
        )

    def test_personal_workspace_is_created_once_and_can_be_switched(self) -> None:
        consultant_headers = self.headers("13850000003", "consultant-test")
        created = self.client.post(
            "/api/v1/workspaces/personal",
            headers=consultant_headers,
            json={"name": "我的客户工作区"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["workspace_type"], "personal")

        duplicate = self.client.post(
            "/api/v1/workspaces/personal",
            headers=consultant_headers,
            json={"name": "第二个个人空间"},
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)

        switched = self.client.post(
            "/api/v1/auth/switch-workspace",
            headers=consultant_headers,
            json={"workspace_id": created.json()["workspace_id"]},
        )
        self.assertEqual(switched.status_code, 200, switched.text)
        self.assertEqual(switched.json()["user"]["workspace_type"], "personal")
        self.assertEqual(switched.json()["user"]["role"], "consultant")

    def test_manager_invitation_is_limited_to_own_team_and_can_be_revoked(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")
        manager_a_headers = self.headers("13850000001", "manager-a-test")
        manager_b_headers = self.headers("13850000002", "manager-b-test")
        consultant_headers = self.headers("13850000003", "consultant-test")

        forbidden_consultant = self.client.post(
            "/api/v1/workspaces/invitations",
            headers=consultant_headers,
            json={"mobile": "13850000020", "role": "consultant"},
        )
        self.assertEqual(
            forbidden_consultant.status_code,
            403,
            forbidden_consultant.text,
        )

        wrong_supervisor = self.client.post(
            "/api/v1/workspaces/invitations",
            headers=manager_a_headers,
            json={
                "mobile": "13850000020",
                "role": "consultant",
                "supervisor_user_id": str(self.manager_b_id),
            },
        )
        self.assertEqual(wrong_supervisor.status_code, 403, wrong_supervisor.text)

        created = self.client.post(
            "/api/v1/workspaces/invitations",
            headers=manager_a_headers,
            json={"mobile": "13850000020", "role": "consultant"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(
            created.json()["supervisor_user_id"],
            str(self.manager_a_id),
        )

        other_manager_list = self.client.get(
            "/api/v1/workspaces/invitations",
            headers=manager_b_headers,
        )
        self.assertEqual(other_manager_list.status_code, 200, other_manager_list.text)
        self.assertEqual(other_manager_list.json(), [])

        forbidden_revoke = self.client.post(
            f"/api/v1/workspaces/invitations/{created.json()['invitation_id']}/revoke",
            headers=manager_b_headers,
        )
        self.assertEqual(forbidden_revoke.status_code, 403, forbidden_revoke.text)

        revoked = self.client.post(
            f"/api/v1/workspaces/invitations/{created.json()['invitation_id']}/revoke",
            headers=admin_headers,
        )
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(revoked.json()["status"], "revoked")

        rejected_token = self.client.post(
            "/api/v1/auth/accept-invitation",
            json={
                "invite_token": created.json()["invite_token"],
                "name": "未加入咨询师",
                "password": "new-user-test",
            },
        )
        self.assertEqual(rejected_token.status_code, 409, rejected_token.text)

    def test_supervisor_reassignment_controls_management_and_offboarding(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")
        manager_a_headers = self.headers("13850000001", "manager-a-test")
        manager_b_headers = self.headers("13850000002", "manager-b-test")

        manager_deactivate = self.client.patch(
            f"/api/v1/users/{self.manager_a_id}",
            headers=admin_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(manager_deactivate.status_code, 422, manager_deactivate.text)
        self.assertIn("仍有在职咨询师", manager_deactivate.json()["detail"])

        reassigned = self.client.patch(
            f"/api/v1/users/{self.consultant_id}/supervisor",
            headers=admin_headers,
            json={"supervisor_user_id": str(self.manager_b_id)},
        )
        self.assertEqual(reassigned.status_code, 200, reassigned.text)
        self.assertEqual(
            reassigned.json()["supervisor_user_id"],
            str(self.manager_b_id),
        )

        former_manager_update = self.client.patch(
            f"/api/v1/users/{self.consultant_id}",
            headers=manager_a_headers,
            json={"name": "不应被修改"},
        )
        self.assertEqual(former_manager_update.status_code, 403, former_manager_update.text)

        new_manager_deactivate = self.client.patch(
            f"/api/v1/users/{self.consultant_id}",
            headers=manager_b_headers,
            json={"status": "inactive"},
        )
        self.assertEqual(new_manager_deactivate.status_code, 200, new_manager_deactivate.text)
        manager_b_handoffs = self.client.get(
            "/api/v1/users/offboarding-handoffs",
            headers=manager_b_headers,
        )
        self.assertEqual(manager_b_handoffs.status_code, 200, manager_b_handoffs.text)
        self.assertEqual(len(manager_b_handoffs.json()), 1)
        self.assertEqual(
            manager_b_handoffs.json()[0]["receiving_manager_id"],
            str(self.manager_b_id),
        )
        manager_a_handoffs = self.client.get(
            "/api/v1/users/offboarding-handoffs",
            headers=manager_a_headers,
        )
        self.assertEqual(manager_a_handoffs.status_code, 200, manager_a_handoffs.text)
        self.assertEqual(manager_a_handoffs.json(), [])

    def test_owner_transfer_changes_high_privilege_immediately_and_is_audited(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")
        manager_headers = self.headers("13850000001", "manager-a-test")

        transferred = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=admin_headers,
            json={
                "new_owner_user_id": str(self.manager_a_id),
                "confirm_workspace_name": "测试机构",
            },
        )
        self.assertEqual(transferred.status_code, 200, transferred.text)
        self.assertEqual(
            transferred.json()["previous_owner_user_id"],
            str(self.admin_id),
        )
        self.assertEqual(
            transferred.json()["new_owner_user_id"],
            str(self.manager_a_id),
        )

        manager_workspaces = self.client.get(
            "/api/v1/auth/workspaces",
            headers=manager_headers,
        )
        self.assertTrue(manager_workspaces.json()[0]["is_owner"])
        admin_workspaces = self.client.get(
            "/api/v1/auth/workspaces",
            headers=admin_headers,
        )
        self.assertFalse(admin_workspaces.json()[0]["is_owner"])

        old_owner_retry = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=admin_headers,
            json={
                "new_owner_user_id": str(self.manager_b_id),
                "confirm_workspace_name": "测试机构",
            },
        )
        self.assertEqual(old_owner_retry.status_code, 403, old_owner_retry.text)

        db = self.session_factory()
        audit = db.scalar(
            select(OperationAuditLog).where(
                OperationAuditLog.action == "workspace.owner_transfer"
            )
        )
        self.assertIsNotNone(audit)
        self.assertEqual(
            audit.details["new_owner_user_id"],
            str(self.manager_a_id),
        )
        db.close()

    def test_owner_transfer_requires_exact_confirmation_and_active_team_member(self) -> None:
        admin_headers = self.headers("13850000000", "admin-test")

        wrong_confirmation = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=admin_headers,
            json={
                "new_owner_user_id": str(self.manager_a_id),
                "confirm_workspace_name": "错误机构名称",
            },
        )
        self.assertEqual(
            wrong_confirmation.status_code,
            422,
            wrong_confirmation.text,
        )

        self_transfer = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=admin_headers,
            json={
                "new_owner_user_id": str(self.admin_id),
                "confirm_workspace_name": "测试机构",
            },
        )
        self.assertEqual(self_transfer.status_code, 422, self_transfer.text)

        outside_team = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=admin_headers,
            json={
                "new_owner_user_id": str(self.outsider_id),
                "confirm_workspace_name": "测试机构",
            },
        )
        self.assertEqual(outside_team.status_code, 422, outside_team.text)

        personal_headers = self.headers("13850000004", "outsider-test")
        personal_transfer = self.client.post(
            "/api/v1/workspaces/owner-transfer",
            headers=personal_headers,
            json={
                "new_owner_user_id": str(self.admin_id),
                "confirm_workspace_name": "个人使用者的个人工作空间",
            },
        )
        self.assertEqual(
            personal_transfer.status_code,
            422,
            personal_transfer.text,
        )


if __name__ == "__main__":
    unittest.main()
