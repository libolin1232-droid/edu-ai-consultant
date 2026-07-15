from app.db.base import Base
from app.db.session import engine
from app.scripts.migrate_knowledge_review import migrate_knowledge_review_schema


def main() -> None:
    Base.metadata.create_all(bind=engine)
    migrate_knowledge_review_schema()


if __name__ == "__main__":
    main()
