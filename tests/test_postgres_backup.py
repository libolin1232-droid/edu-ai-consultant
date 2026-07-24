from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app.services.postgres_backup_service import (
    PostgreSQLBackupError,
    PostgreSQLBackupVerificationError,
    create_postgresql_backup,
    postgres_command_environment,
    restore_postgresql_backup_to_empty_database,
    verify_postgresql_backup,
)


DATABASE_URL = (
    "postgresql+psycopg://backup_user:private-password@db.example:5433/edu_ai"
    "?sslmode=require"
)


class PostgreSQLBackupTestCase(unittest.TestCase):
    def fake_postgres_run(self, command, **kwargs):
        tool_name = Path(command[0]).name.lower()
        if tool_name.startswith("pg_dump") and "--version" in command:
            return subprocess.CompletedProcess(command, 0, "pg_dump (PostgreSQL) 17.2\n", "")
        if tool_name.startswith("pg_dump"):
            output_path = Path(command[command.index("--file") + 1])
            output_path.write_bytes(b"synthetic-postgresql-custom-backup")
            return subprocess.CompletedProcess(command, 0, "", "")
        if tool_name.startswith("pg_restore") and "--list" in command:
            listing = (
                "; Archive created at 2026-07-24\n"
                "1; 0 0 TABLE public users backup_user\n"
                "2; 0 0 TABLE public customers backup_user\n"
            )
            return subprocess.CompletedProcess(command, 0, listing, "")
        if tool_name.startswith("pg_restore"):
            return subprocess.CompletedProcess(command, 0, "", "")
        raise AssertionError(f"Unexpected command: {command}")

    def test_connection_password_stays_in_environment(self) -> None:
        environment = postgres_command_environment(DATABASE_URL, base_environment={})
        self.assertEqual(environment["PGPASSWORD"], "private-password")
        self.assertEqual(environment["PGHOST"], "db.example")
        self.assertEqual(environment["PGPORT"], "5433")
        self.assertEqual(environment["PGSSLMODE"], "require")

    @patch("app.services.postgres_backup_service.shutil.which", side_effect=lambda name: name)
    @patch("app.services.postgres_backup_service.subprocess.run")
    def test_backup_and_offline_verification_detect_tampering(self, run_mock, which_mock) -> None:
        run_mock.side_effect = self.fake_postgres_run
        with tempfile.TemporaryDirectory() as temp_dir:
            result = create_postgresql_backup(DATABASE_URL, output_dir=temp_dir)
            self.assertTrue(result.backup_path.is_file())
            self.assertTrue(result.manifest_path.is_file())
            self.assertEqual(result.manifest.object_count, 2)
            self.assertEqual(result.manifest.source_server, "db.example:5433")
            self.assertNotIn("private-password", result.manifest_path.read_text(encoding="utf-8"))

            verified = verify_postgresql_backup(result.backup_path)
            self.assertEqual(verified.sha256, result.manifest.sha256)
            result.backup_path.write_bytes(b"tampered")
            with self.assertRaises(PostgreSQLBackupVerificationError):
                verify_postgresql_backup(result.backup_path)

        all_commands = [" ".join(call.args[0]) for call in run_mock.call_args_list]
        self.assertTrue(all("private-password" not in command for command in all_commands))

    @patch("app.services.postgres_backup_service._database_tables")
    @patch("app.services.postgres_backup_service.shutil.which", side_effect=lambda name: name)
    @patch("app.services.postgres_backup_service.subprocess.run")
    def test_restore_only_allows_empty_target_database(
        self,
        run_mock,
        which_mock,
        tables_mock,
    ) -> None:
        run_mock.side_effect = self.fake_postgres_run
        with tempfile.TemporaryDirectory() as temp_dir:
            backup = create_postgresql_backup(DATABASE_URL, output_dir=temp_dir)
            tables_mock.return_value = ("users",)
            with self.assertRaisesRegex(PostgreSQLBackupError, "已存在数据表"):
                restore_postgresql_backup_to_empty_database(
                    backup_path=backup.backup_path,
                    target_database_url=DATABASE_URL.replace("edu_ai", "edu_ai_restore"),
                )

            tables_mock.side_effect = [(), ("users", "customers")]
            restored = restore_postgresql_backup_to_empty_database(
                backup_path=backup.backup_path,
                target_database_url=DATABASE_URL.replace("edu_ai", "edu_ai_restore"),
            )
            self.assertEqual(restored.restored_tables, ("users", "customers"))
            restore_calls = [
                call
                for call in run_mock.call_args_list
                if "--dbname" in call.args[0]
            ]
            self.assertEqual(len(restore_calls), 1)
            self.assertNotIn("private-password", " ".join(restore_calls[0].args[0]))


if __name__ == "__main__":
    unittest.main()
