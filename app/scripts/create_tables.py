from app.db.base import Base
from app.db.session import engine
from app.scripts.migrate_customer_import import migrate_customer_import_schema
from app.scripts.migrate_customer_profile import migrate_customer_profile_schema
from app.scripts.migrate_knowledge_review import migrate_knowledge_review_schema
from app.scripts.migrate_workspace_scope import migrate_workspace_scope_schema


def main() -> None:
    Base.metadata.create_all(bind=engine)
    migrate_workspace_scope_schema()
    migrate_knowledge_review_schema()
    migrate_customer_import_schema()
    migrate_customer_profile_schema()


if __name__ == "__main__":
    main()
