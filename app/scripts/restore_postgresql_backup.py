from argparse import ArgumentParser, Namespace
import os

from sqlalchemy.engine import make_url

from app.core.config import settings
from app.services.postgres_backup_service import (
    PostgreSQLBackupError,
    restore_postgresql_backup_to_empty_database,
)


CONFIRMATION = "RESTORE-INTO-EMPTY-POSTGRESQL"


def parse_args() -> Namespace:
    parser = ArgumentParser(description="将 PostgreSQL 备份恢复到另一个空数据库。")
    parser.add_argument("--backup", required=True, help="需要恢复的 .dump 备份文件。")
    parser.add_argument(
        "--target-url-env",
        default="RESTORE_DATABASE_URL",
        help="保存恢复目标连接地址的环境变量名，默认 RESTORE_DATABASE_URL。",
    )
    parser.add_argument("--confirm", required=True, help=f"必须输入 {CONFIRMATION}")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.confirm != CONFIRMATION:
        raise PostgreSQLBackupError("确认文字不正确，未执行恢复。")
    target_database_url = os.environ.get(args.target_url_env)
    if not target_database_url:
        raise PostgreSQLBackupError(f"环境变量 {args.target_url_env} 未配置。")
    if make_url(target_database_url) == make_url(settings.database_url):
        raise PostgreSQLBackupError("恢复目标不能是当前运行数据库，请使用独立空库。")

    result = restore_postgresql_backup_to_empty_database(
        backup_path=args.backup,
        target_database_url=target_database_url,
    )
    print(
        "PostgreSQL 恢复完成："
        f"target={result.target_server}/{result.database_name}, "
        f"tables={len(result.restored_tables)}"
    )


if __name__ == "__main__":
    main()
