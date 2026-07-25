from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User, UserRole, UserStatus
from app.services.system_service import add_audit_log
from app.models.workspace import WorkspaceType
from app.services.workspace_service import add_workspace_member, create_workspace


DEMO_MOBILES = {
    "13800000000",
    "13800000001",
    "13800000002",
    "13800000003",
}
DEMO_PASSWORDS = {
    "demo123456",
    "manager123456",
    "principal123456",
    "admin123456",
}


def create_initial_admin(
    db: Session,
    *,
    name: str,
    mobile: str,
    password: str,
    workspace_name: str = "正式机构",
) -> User:
    name = name.strip()
    mobile = mobile.strip()
    if not name or len(name) > 50:
        raise ValueError("管理员姓名必须为 1 至 50 个字符。")
    if len(mobile) < 6 or len(mobile) > 30:
        raise ValueError("管理员手机号必须为 6 至 30 个字符。")
    if len(password) < 12 or len(password) > 72:
        raise ValueError("首个管理员密码必须为 12 至 72 个字符。")
    if mobile in DEMO_MOBILES or password in DEMO_PASSWORDS:
        raise ValueError("正式管理员不能使用演示账号或演示密码。")

    user_count = db.scalar(select(func.count()).select_from(User)) or 0
    if user_count:
        raise RuntimeError("系统已存在账号，禁止再次初始化首个管理员。")

    user = User(
        name=name,
        mobile=mobile,
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
        password_hash=hash_password(password),
    )
    db.add(user)
    db.flush()
    workspace = create_workspace(
        db,
        name=workspace_name,
        workspace_type=WorkspaceType.TEAM,
    )
    add_workspace_member(
        db,
        workspace_id=workspace.workspace_id,
        user=user,
        role=UserRole.ADMIN,
        is_owner=True,
    )
    add_audit_log(
        db,
        action="system.bootstrap_admin",
        entity_type="user",
        entity_id=user.user_id,
        actor_id=user.user_id,
        summary="创建系统首个正式管理员",
        details={
            "role": user.role.value,
            "status": user.status.value,
            "workspace_id": str(workspace.workspace_id),
        },
    )
    db.commit()
    db.refresh(user)
    return user
