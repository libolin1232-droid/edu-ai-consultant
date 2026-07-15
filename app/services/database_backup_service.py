from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
from typing import Any

from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKUP_FORMAT_VERSION = 1


class BackupError(RuntimeError):
    pass


class BackupVerificationError(BackupError):
    pass


@dataclass(frozen=True)
class BackupManifest:
    format_version: int
    created_at: str
    database_filename: str
    backup_filename: str
    sha256: str
    size_bytes: int
    quick_check: str
    table_counts: dict[str, int]


@dataclass(frozen=True)
class BackupResult:
    backup_path: Path
    manifest_path: Path
    manifest: BackupManifest


@dataclass(frozen=True)
class RestoreResult:
    restored_database_path: Path
    source_backup_path: Path
    safety_backup_path: Path | None


def resolve_sqlite_database_path(database_url: str) -> Path:
    url = make_url(database_url)
    if not url.drivername.startswith("sqlite"):
        raise BackupError("当前备份工具只支持 SQLite；PostgreSQL 请使用 pg_dump。")
    if not url.database or url.database == ":memory:":
        raise BackupError("内存数据库无法进行文件备份。")
    database_path = Path(url.database)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    return database_path.resolve()


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inspect_database(path: Path) -> tuple[str, dict[str, int]]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        quick_check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
        table_names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        table_counts = {}
        for table_name in table_names:
            quoted_name = table_name.replace('"', '""')
            count = connection.execute(f'SELECT COUNT(*) FROM "{quoted_name}"').fetchone()[0]
            table_counts[table_name] = int(count)
        return quick_check, table_counts
    finally:
        connection.close()


def _manifest_path(backup_path: Path) -> Path:
    return backup_path.with_suffix(backup_path.suffix + ".manifest.json")


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def create_sqlite_backup(
    database_url: str,
    output_dir: Path | str = PROJECT_ROOT / "backups",
    prefix: str = "edu_ai",
) -> BackupResult:
    database_path = resolve_sqlite_database_path(database_url)
    if not database_path.is_file():
        raise BackupError(f"数据库文件不存在：{database_path}")

    destination_dir = Path(output_dir).resolve()
    destination_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = destination_dir / f"{prefix}_{timestamp}.sqlite3"
    temporary_path = backup_path.with_suffix(".sqlite3.tmp")

    try:
        source = sqlite3.connect(f"file:{database_path.as_posix()}?mode=ro", uri=True)
        try:
            destination = sqlite3.connect(temporary_path)
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()
        quick_check, table_counts = _inspect_database(temporary_path)
        if quick_check.lower() != "ok":
            raise BackupVerificationError(f"备份完整性检查失败：{quick_check}")
        os.replace(temporary_path, backup_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    manifest = BackupManifest(
        format_version=BACKUP_FORMAT_VERSION,
        created_at=datetime.now(timezone.utc).isoformat(),
        database_filename=database_path.name,
        backup_filename=backup_path.name,
        sha256=_file_sha256(backup_path),
        size_bytes=backup_path.stat().st_size,
        quick_check=quick_check,
        table_counts=table_counts,
    )
    manifest_path = _manifest_path(backup_path)
    _write_json_atomic(manifest_path, asdict(manifest))
    return BackupResult(backup_path, manifest_path, manifest)


def verify_sqlite_backup(backup_path: Path | str) -> BackupManifest:
    path = Path(backup_path).resolve()
    manifest_path = _manifest_path(path)
    if not path.is_file() or not manifest_path.is_file():
        raise BackupVerificationError("备份文件或校验清单不存在。")
    try:
        manifest = BackupManifest(**json.loads(manifest_path.read_text(encoding="utf-8")))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise BackupVerificationError("备份校验清单格式无效。") from exc
    if manifest.format_version != BACKUP_FORMAT_VERSION:
        raise BackupVerificationError("备份格式版本不受支持。")
    if manifest.backup_filename != path.name:
        raise BackupVerificationError("备份文件名与校验清单不一致。")
    if manifest.size_bytes != path.stat().st_size:
        raise BackupVerificationError("备份文件大小与校验清单不一致。")
    if manifest.sha256 != _file_sha256(path):
        raise BackupVerificationError("备份文件校验值不一致，文件可能已损坏或被修改。")
    try:
        quick_check, table_counts = _inspect_database(path)
    except sqlite3.DatabaseError as exc:
        raise BackupVerificationError("备份不是可读取的 SQLite 数据库。") from exc
    if quick_check.lower() != "ok":
        raise BackupVerificationError(f"备份完整性检查失败：{quick_check}")
    if table_counts != manifest.table_counts:
        raise BackupVerificationError("备份数据表数量与校验清单不一致。")
    return manifest


def restore_sqlite_backup(
    database_url: str,
    backup_path: Path | str,
    safety_backup_dir: Path | str = PROJECT_ROOT / "backups",
) -> RestoreResult:
    source_backup_path = Path(backup_path).resolve()
    verify_sqlite_backup(source_backup_path)
    database_path = resolve_sqlite_database_path(database_url)
    if source_backup_path == database_path:
        raise BackupError("备份文件不能与当前数据库文件相同。")

    safety_backup_path = None
    if database_path.is_file():
        safety_backup = create_sqlite_backup(
            database_url=database_url,
            output_dir=safety_backup_dir,
            prefix="pre_restore",
        )
        safety_backup_path = safety_backup.backup_path

    database_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = database_path.with_suffix(database_path.suffix + ".restore.tmp")
    try:
        shutil.copy2(source_backup_path, temporary_path)
        try:
            quick_check, _ = _inspect_database(temporary_path)
        except sqlite3.DatabaseError as exc:
            raise BackupVerificationError("待恢复文件不是可读取的 SQLite 数据库。") from exc
        if quick_check.lower() != "ok":
            raise BackupVerificationError(f"待恢复文件完整性检查失败：{quick_check}")
        os.replace(temporary_path, database_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    return RestoreResult(
        restored_database_path=database_path,
        source_backup_path=source_backup_path,
        safety_backup_path=safety_backup_path,
    )
