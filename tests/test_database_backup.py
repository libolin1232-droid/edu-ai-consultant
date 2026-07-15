import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.services.database_backup_service import (
    BackupError,
    BackupVerificationError,
    create_sqlite_backup,
    restore_sqlite_backup,
    verify_sqlite_backup,
)


class DatabaseBackupTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.database_path = self.root / "local.db"
        self.backup_dir = self.root / "backups"
        self.database_url = f"sqlite:///{self.database_path.as_posix()}"
        connection = sqlite3.connect(self.database_path)
        connection.execute("CREATE TABLE customers (customer_id TEXT PRIMARY KEY, parent_name TEXT NOT NULL)")
        connection.execute("INSERT INTO customers VALUES ('customer-1', 'Original Parent')")
        connection.commit()
        connection.close()

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def customer_names(self, database_path: Path) -> list[str]:
        connection = sqlite3.connect(database_path)
        try:
            return [row[0] for row in connection.execute("SELECT parent_name FROM customers ORDER BY customer_id")]
        finally:
            connection.close()

    def test_backup_creates_verified_snapshot_and_manifest(self) -> None:
        result = create_sqlite_backup(self.database_url, self.backup_dir)
        manifest = verify_sqlite_backup(result.backup_path)

        self.assertTrue(result.backup_path.is_file())
        self.assertTrue(result.manifest_path.is_file())
        self.assertEqual(manifest.quick_check, "ok")
        self.assertEqual(manifest.table_counts, {"customers": 1})
        self.assertEqual(self.customer_names(result.backup_path), ["Original Parent"])
        manifest_json = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest_json["sha256"], manifest.sha256)

    def test_restore_keeps_safety_backup_and_restores_original_data(self) -> None:
        original_backup = create_sqlite_backup(self.database_url, self.backup_dir)
        connection = sqlite3.connect(self.database_path)
        connection.execute("INSERT INTO customers VALUES ('customer-2', 'Later Parent')")
        connection.commit()
        connection.close()

        restored = restore_sqlite_backup(
            database_url=self.database_url,
            backup_path=original_backup.backup_path,
            safety_backup_dir=self.backup_dir,
        )

        self.assertEqual(self.customer_names(self.database_path), ["Original Parent"])
        self.assertIsNotNone(restored.safety_backup_path)
        verify_sqlite_backup(restored.safety_backup_path)
        self.assertEqual(
            self.customer_names(restored.safety_backup_path),
            ["Original Parent", "Later Parent"],
        )

    def test_modified_or_unsupported_backup_is_rejected(self) -> None:
        result = create_sqlite_backup(self.database_url, self.backup_dir)
        with result.backup_path.open("ab") as target:
            target.write(b"modified")
        with self.assertRaises(BackupVerificationError):
            verify_sqlite_backup(result.backup_path)
        with self.assertRaises(BackupError):
            create_sqlite_backup("sqlite:///:memory:", self.backup_dir)
        with self.assertRaises(BackupError):
            create_sqlite_backup("postgresql://example.invalid/database", self.backup_dir)


if __name__ == "__main__":
    unittest.main()
