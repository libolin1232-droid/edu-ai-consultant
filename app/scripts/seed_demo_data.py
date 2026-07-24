from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User, UserRole, UserStatus
from app.services.demo_data_guard import ensure_demo_data_allowed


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
            print(f'Demo user ready: {account["mobile"]} / {account["password"]} / {account["role"].value}')
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    main()
