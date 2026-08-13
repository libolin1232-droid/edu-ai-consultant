from uuid import uuid4

from sqlalchemy.engine import URL, make_url


ISOLATION_DATABASE_SUFFIX = "_isolation_test"
ISOLATION_SCHEMA_PREFIX = "edu_ai_isolation_"


def validate_postgresql_isolation_test_url(database_url: str) -> URL:
    """Reject any target that could plausibly be a normal application database."""
    url = make_url(database_url.strip())
    if url.get_backend_name() != "postgresql":
        raise RuntimeError("PostgreSQL isolation acceptance requires a PostgreSQL URL.")

    database_name = (url.database or "").strip().lower()
    if not database_name.endswith(ISOLATION_DATABASE_SUFFIX):
        raise RuntimeError(
            "Isolation acceptance only allows a dedicated database whose name ends "
            f"with {ISOLATION_DATABASE_SUFFIX}."
        )
    return url


def new_isolation_schema_name() -> str:
    return f"{ISOLATION_SCHEMA_PREFIX}{uuid4().hex}"
