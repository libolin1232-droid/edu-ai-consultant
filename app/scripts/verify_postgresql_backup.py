from argparse import ArgumentParser, Namespace

from app.services.postgres_backup_service import verify_postgresql_backup


def parse_args() -> Namespace:
    parser = ArgumentParser(description="离线校验 PostgreSQL 备份及清单。")
    parser.add_argument("--backup", required=True, help="需要校验的 .dump 备份文件。")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest = verify_postgresql_backup(args.backup)
    print(
        "PostgreSQL 备份校验通过："
        f"database={manifest.database_name}, objects={manifest.object_count}, "
        f"created_at={manifest.created_at}"
    )


if __name__ == "__main__":
    main()
