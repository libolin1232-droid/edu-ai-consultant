from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL, make_url


PROJECT_ROOT = Path(__file__).resolve().parents[2]
POSTGRES_BACKUP_FORMAT_VERSION = 1


class PostgreSQLBackupError(RuntimeError):
    pass


class PostgreSQLBackupVerificationError(PostgreSQLBackupError):
    pass


@dataclass(frozen=True)
class PostgreSQLBackupManifest:
    format_version: int
    created_at: str
    source_server: str
    database_name: str
    backup_filename: str
    sha256: str
    size_bytes: int
    pg_dump_version: str
    object_count: int


@dataclass(frozen=True)
class PostgreSQLBackupResult:
    backup_path: Path
    manifest_path: Path
    manifest: PostgreSQLBackupManifest


@dataclass(frozen=True)
class PostgreSQLRestoreResult:
    backup_path: Path
    target_server: str
    database_name: str
    restored_tables: tuple[str, ...]


def _postgres_url(database_url: str) -> URL:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise PostgreSQLBackupError("PostgreSQL 备份工具不能用于 SQLite。")
    if not url.host or not url.database or not url.username:
        raise PostgreSQLBackupError("PostgreSQL 连接必须包含主机、数据库名和账号。")
    return url


def postgres_command_environment(
    database_url: str,
    *,
    base_environment: dict[str, str] | None = None,
) -> dict[str, str]:
    url = _postgres_url(database_url)
    environment = dict(base_environment if base_environment is not None else os.environ)
    environment.update(
        {
            "PGHOST": url.host or "",
            "PGPORT": str(url.port or 5432),
            "PGUSER": url.username or "",
            "PGDATABASE": url.database or "",
        }
    )
    if url.password:
        environment["PGPASSWORD"] = url.password
    for query_key, environment_key in {
        "sslmode": "PGSSLMODE",
        "sslrootcert": "PGSSLROOTCERT",
        "sslcert": "PGSSLCERT",
        "sslkey": "PGSSLKEY",
    }.items():
        value = url.query.get(query_key)
        if value:
            environment[environment_key] = str(value)
    return environment


def _server_label(url: URL) -> str:
    return f"{url.host}:{url.port or 5432}"


def _resolve_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise PostgreSQLBackupError(
            f"未找到 {name}，请在部署服务器安装 PostgreSQL 客户端工具并加入 PATH。"
        )
    return path


def _run_tool(command: list[str], *, environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise PostgreSQLBackupError(f"无法启动 PostgreSQL 工具：{Path(command[0]).name}") from exc
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "未返回错误详情").strip()
        raise PostgreSQLBackupError(
            f"{Path(command[0]).name} 执行失败：{message[:500]}"
        )
    return result


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _list_backup_objects(
    backup_path: Path,
    *,
    pg_restore_path: str,
    environment: dict[str, str],
) -> int:
    result = _run_tool(
        [pg_restore_path, "--list", str(backup_path)],
        environment=environment,
    )
    object_lines = [
        line
        for line in result.stdout.splitlines()
        if line.strip() and not line.lstrip().startswith(";")
    ]
    if not object_lines:
        raise PostgreSQLBackupVerificationError("备份中没有可恢复对象。")
    return len(object_lines)


def create_postgresql_backup(
    database_url: str,
    *,
    output_dir: Path | str = PROJECT_ROOT / "backups" / "postgresql",
    prefix: str = "edu_ai_postgresql",
) -> PostgreSQLBackupResult:
    url = _postgres_url(database_url)
    environment = postgres_command_environment(database_url)
    pg_dump_path = _resolve_tool("pg_dump")
    pg_restore_path = _resolve_tool("pg_restore")
    version = _run_tool([pg_dump_path, "--version"], environment=environment).stdout.strip()
    destination_dir = Path(output_dir).resolve()
    destination_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = destination_dir / f"{prefix}_{timestamp}.dump"
    temporary_path = backup_path.with_suffix(".dump.tmp")

    try:
        _run_tool(
            [
                pg_dump_path,
                "--format=custom",
                "--compress=6",
                "--no-owner",
                "--no-privileges",
                "--file",
                str(temporary_path),
            ],
            environment=environment,
        )
        if not temporary_path.is_file() or temporary_path.stat().st_size == 0:
            raise PostgreSQLBackupVerificationError("pg_dump 未生成有效备份文件。")
        object_count = _list_backup_objects(
            temporary_path,
            pg_restore_path=pg_restore_path,
            environment=environment,
        )
        os.replace(temporary_path, backup_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    manifest = PostgreSQLBackupManifest(
        format_version=POSTGRES_BACKUP_FORMAT_VERSION,
        created_at=datetime.now(timezone.utc).isoformat(),
        source_server=_server_label(url),
        database_name=url.database or "",
        backup_filename=backup_path.name,
        sha256=_file_sha256(backup_path),
        size_bytes=backup_path.stat().st_size,
        pg_dump_version=version,
        object_count=object_count,
    )
    manifest_path = _manifest_path(backup_path)
    _write_json_atomic(manifest_path, asdict(manifest))
    return PostgreSQLBackupResult(backup_path, manifest_path, manifest)


def verify_postgresql_backup(backup_path: Path | str) -> PostgreSQLBackupManifest:
    path = Path(backup_path).resolve()
    manifest_path = _manifest_path(path)
    if not path.is_file() or not manifest_path.is_file():
        raise PostgreSQLBackupVerificationError("备份文件或校验清单不存在。")
    try:
        manifest = PostgreSQLBackupManifest(
            **json.loads(manifest_path.read_text(encoding="utf-8"))
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise PostgreSQLBackupVerificationError("备份校验清单格式无效。") from exc
    if manifest.format_version != POSTGRES_BACKUP_FORMAT_VERSION:
        raise PostgreSQLBackupVerificationError("备份格式版本不受支持。")
    if manifest.backup_filename != path.name:
        raise PostgreSQLBackupVerificationError("备份文件名与校验清单不一致。")
    if manifest.size_bytes != path.stat().st_size or manifest.sha256 != _file_sha256(path):
        raise PostgreSQLBackupVerificationError("备份文件校验值不一致，文件可能已损坏。")

    object_count = _list_backup_objects(
        path,
        pg_restore_path=_resolve_tool("pg_restore"),
        environment=dict(os.environ),
    )
    if object_count != manifest.object_count:
        raise PostgreSQLBackupVerificationError("备份对象数量与校验清单不一致。")
    return manifest


def _database_tables(database_url: str) -> tuple[str, ...]:
    target_engine = create_engine(database_url, future=True, pool_pre_ping=True)
    try:
        return tuple(sorted(inspect(target_engine).get_table_names()))
    finally:
        target_engine.dispose()


def restore_postgresql_backup_to_empty_database(
    *,
    backup_path: Path | str,
    target_database_url: str,
) -> PostgreSQLRestoreResult:
    manifest = verify_postgresql_backup(backup_path)
    target_url = _postgres_url(target_database_url)
    existing_tables = _database_tables(target_database_url)
    if existing_tables:
        raise PostgreSQLBackupError(
            f"恢复目标已存在数据表，已拒绝覆盖：{', '.join(existing_tables[:8])}"
        )

    environment = postgres_command_environment(target_database_url)
    _run_tool(
        [
            _resolve_tool("pg_restore"),
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            "--dbname",
            target_url.database or "",
            str(Path(backup_path).resolve()),
        ],
        environment=environment,
    )
    restored_tables = _database_tables(target_database_url)
    if not restored_tables:
        raise PostgreSQLBackupVerificationError("恢复命令完成，但目标数据库中没有数据表。")
    return PostgreSQLRestoreResult(
        backup_path=Path(backup_path).resolve(),
        target_server=_server_label(target_url),
        database_name=target_url.database or manifest.database_name,
        restored_tables=restored_tables,
    )
