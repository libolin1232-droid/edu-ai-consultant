#!/bin/sh
set -eu

backup_dir="/backups"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
filename="edu_ai_postgresql_${timestamp}.dump"
temporary_path="${backup_dir}/.${filename}.tmp.$$"
final_path="${backup_dir}/${filename}"
metadata_path="${final_path}.metadata.txt"

mkdir -p "${backup_dir}"
trap 'rm -f "${temporary_path}" "${metadata_path}.tmp"' EXIT

pg_dump \
  --host=db \
  --port=5432 \
  --username="${POSTGRES_USER}" \
  --dbname="${POSTGRES_DB}" \
  --format=custom \
  --compress=6 \
  --no-password \
  --file="${temporary_path}"

pg_restore --list "${temporary_path}" >/dev/null
mv "${temporary_path}" "${final_path}"

object_count="$(
  pg_restore --list "${final_path}" \
    | awk 'BEGIN { count = 0 } !/^;/ && NF > 0 { count += 1 } END { print count }'
)"
sha256="$(
  sha256sum "${final_path}" | awk '{ print $1 }'
)"

{
  printf 'created_at_utc=%s\n' "${timestamp}"
  printf 'database=%s\n' "${POSTGRES_DB}"
  printf 'source=db:5432\n'
  printf 'sha256=%s\n' "${sha256}"
  printf 'object_count=%s\n' "${object_count}"
  printf 'tool=%s\n' "$(pg_dump --version)"
} >"${metadata_path}.tmp"
mv "${metadata_path}.tmp" "${metadata_path}"

trap - EXIT
printf 'PostgreSQL backup created: %s\n' "${final_path}"
