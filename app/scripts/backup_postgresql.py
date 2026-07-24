from argparse import ArgumentParser, Namespace

from app.core.config import settings
from app.services.postgres_backup_service import create_postgresql_backup


def parse_args() -> Namespace:
    parser = ArgumentParser(description="创建 PostgreSQL 自校验备份。")
    parser.add_argument(
        "--output-dir",
        default="backups/postgresql",
        help="备份保存目录，默认 backups/postgresql。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = create_postgresql_backup(
        settings.database_url,
        output_dir=args.output_dir,
    )
    print(f"PostgreSQL 备份完成：{result.backup_path}")
    print(f"校验清单：{result.manifest_path}")
    print(f"可恢复对象：{result.manifest.object_count}")


if __name__ == "__main__":
    main()
