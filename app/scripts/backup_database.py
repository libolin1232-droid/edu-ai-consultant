import argparse
from pathlib import Path

from app.core.config import settings
from app.services.database_backup_service import BackupError, create_sqlite_backup


def main() -> None:
    parser = argparse.ArgumentParser(description="创建并校验教培 AI 项目的 SQLite 数据库备份。")
    parser.add_argument("--output-dir", default="backups", help="备份保存目录，默认 backups。")
    args = parser.parse_args()
    try:
        result = create_sqlite_backup(
            database_url=settings.database_url,
            output_dir=Path(args.output_dir),
        )
    except BackupError as exc:
        raise SystemExit(f"备份失败：{exc}") from exc
    print(f"备份完成：{result.backup_path}")
    print(f"校验清单：{result.manifest_path}")
    print(f"数据表数量：{len(result.manifest.table_counts)}")


if __name__ == "__main__":
    main()
