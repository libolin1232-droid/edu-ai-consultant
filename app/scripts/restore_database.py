import argparse
from pathlib import Path

from app.core.config import settings
from app.services.database_backup_service import BackupError, restore_sqlite_backup


def main() -> None:
    parser = argparse.ArgumentParser(description="校验并恢复教培 AI 项目的 SQLite 数据库。")
    parser.add_argument("--backup", required=True, help="需要恢复的 .sqlite3 备份文件。")
    parser.add_argument(
        "--confirm-restore",
        action="store_true",
        help="确认覆盖当前数据库；恢复前仍会自动创建保险备份。",
    )
    args = parser.parse_args()
    if not args.confirm_restore:
        raise SystemExit("未执行恢复：请停止开发服务并增加 --confirm-restore 明确确认。")
    try:
        result = restore_sqlite_backup(
            database_url=settings.database_url,
            backup_path=Path(args.backup),
        )
    except BackupError as exc:
        raise SystemExit(f"恢复失败：{exc}") from exc
    print(f"恢复完成：{result.restored_database_path}")
    if result.safety_backup_path:
        print(f"恢复前保险备份：{result.safety_backup_path}")


if __name__ == "__main__":
    main()
