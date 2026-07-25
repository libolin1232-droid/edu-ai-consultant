from argparse import ArgumentParser, Namespace
from getpass import getpass

from app.db.session import SessionLocal
from app.services.production_bootstrap_service import create_initial_admin


def parse_args() -> Namespace:
    parser = ArgumentParser(description="为全新空数据库创建首个正式管理员。")
    parser.add_argument("--name", required=True, help="管理员姓名")
    parser.add_argument("--mobile", required=True, help="管理员登录手机号")
    parser.add_argument("--workspace-name", required=True, help="首个机构工作空间名称")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    password = getpass("请输入管理员密码（至少 12 位，不会显示）: ")
    confirmation = getpass("请再次输入管理员密码: ")
    if password != confirmation:
        raise RuntimeError("两次输入的密码不一致。")

    db = SessionLocal()
    try:
        user = create_initial_admin(
            db,
            name=args.name,
            mobile=args.mobile,
            password=password,
            workspace_name=args.workspace_name,
        )
        print(f"首个正式管理员已创建：{user.name} / {user.mobile}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
