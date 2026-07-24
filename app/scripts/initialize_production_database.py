from argparse import ArgumentParser, Namespace

from sqlalchemy.engine import make_url

from app.core.config import settings
from app.services.production_database_service import initialize_clean_production_database


CONFIRMATION = "INITIALIZE-EMPTY-PRODUCTION-DATABASE"


def parse_args() -> Namespace:
    parser = ArgumentParser(description="在全新空 PostgreSQL 数据库中创建正式表结构。")
    parser.add_argument(
        "--confirm",
        required=True,
        help=f"必须输入 {CONFIRMATION}",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.confirm != CONFIRMATION:
        raise RuntimeError("确认文字不正确，未执行生产数据库初始化。")

    safe_url = make_url(settings.database_url).render_as_string(hide_password=True)
    print(f"准备初始化空生产数据库：{safe_url}")
    result = initialize_clean_production_database()
    print(f"生产数据库初始化完成：dialect={result.dialect}, tables={len(result.table_names)}")


if __name__ == "__main__":
    main()
