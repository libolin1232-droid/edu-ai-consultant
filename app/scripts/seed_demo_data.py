from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User, UserRole, UserStatus


def main() -> None:
    db = SessionLocal()
    try:
        existing = db.scalar(select(User).where(User.mobile == "13800000000"))
        if existing:
            print("Demo user already exists.")
            return

        user = User(
            name="演示咨询师",
            mobile="13800000000",
            role=UserRole.CONSULTANT,
            status=UserStatus.ACTIVE,
            password_hash=hash_password("demo123456"),
        )
        db.add(user)
        db.commit()
        print("Demo user created: 13800000000 / demo123456")
    finally:
        db.close()


if __name__ == "__main__":
    main()
