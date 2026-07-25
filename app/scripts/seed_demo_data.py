from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
    WorkspaceType,
)
from app.services.demo_data_guard import ensure_demo_data_allowed
from app.services.workspace_service import add_workspace_member, create_workspace


DEMO_ACCOUNTS = [
    {
        "name": "演示咨询师",
        "mobile": "13800000000",
        "password": "demo123456",
        "role": UserRole.CONSULTANT,
        "feishu_open_id": "ou_demo_consultant",
        "feishu_union_id": "on_demo_consultant",
    },
    {
        "name": "演示主管",
        "mobile": "13800000001",
        "password": "manager123456",
        "role": UserRole.CONSULTANT_MANAGER,
        "feishu_open_id": "ou_demo_manager",
        "feishu_union_id": "on_demo_manager",
    },
    {
        "name": "演示校长",
        "mobile": "13800000002",
        "password": "principal123456",
        "role": UserRole.PRINCIPAL,
        "feishu_open_id": "ou_demo_principal",
        "feishu_union_id": "on_demo_principal",
    },
    {
        "name": "演示管理员",
        "mobile": "13800000003",
        "password": "admin123456",
        "role": UserRole.ADMIN,
        "feishu_open_id": "ou_demo_admin",
        "feishu_union_id": "on_demo_admin",
    },
]


def main() -> None:
    ensure_demo_data_allowed()
    db = SessionLocal()
    try:
        workspace = db.scalar(
            select(Workspace).where(Workspace.name == "本校区演示空间")
        )
        if not workspace:
            workspace = db.scalar(
                select(Workspace)
                .where(Workspace.workspace_type == WorkspaceType.TEAM)
                .order_by(Workspace.created_at.asc())
            )
        if not workspace:
            workspace = create_workspace(
                db,
                name="本校区演示空间",
                workspace_type=WorkspaceType.TEAM,
            )
        workspace.status = WorkspaceStatus.ACTIVE
        users_by_role: dict[UserRole, User] = {}
        for account in DEMO_ACCOUNTS:
            user = db.scalar(select(User).where(User.mobile == account["mobile"]))
            is_new_user = user is None
            if not user:
                user = User(mobile=account["mobile"])
                db.add(user)
            user.name = account["name"]
            user.role = account["role"]
            user.status = UserStatus.ACTIVE
            user.password_hash = hash_password(account["password"])
            if is_new_user:
                user.feishu_open_id = account["feishu_open_id"]
                user.feishu_union_id = account["feishu_union_id"]
            db.flush()
            users_by_role[account["role"]] = user
            print(f'Demo user ready: {account["mobile"]} / {account["password"]} / {account["role"].value}')
        manager = users_by_role[UserRole.CONSULTANT_MANAGER]
        for account in DEMO_ACCOUNTS:
            user = users_by_role[account["role"]]
            membership = db.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == workspace.workspace_id,
                    WorkspaceMembership.user_id == user.user_id,
                )
            )
            if not membership:
                membership = add_workspace_member(
                    db,
                    workspace_id=workspace.workspace_id,
                    user=user,
                    role=account["role"],
                    is_owner=account["role"] == UserRole.ADMIN,
                    supervisor_user_id=(
                        manager.user_id
                        if account["role"] == UserRole.CONSULTANT
                        else None
                    ),
                )
            membership.role = account["role"]
            membership.status = MembershipStatus.ACTIVE
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    main()
