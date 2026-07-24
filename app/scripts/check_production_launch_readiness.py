from app.db.session import SessionLocal
from app.services.production_launch_readiness_service import (
    inspect_production_launch_readiness,
)


def main() -> None:
    db = SessionLocal()
    try:
        result = inspect_production_launch_readiness(db)
    finally:
        db.close()

    for check in result.checks:
        marker = "通过" if check.status == "ok" else "阻止上线"
        print(f"[{marker}] {check.name}：{check.message}")
    if not result.ready:
        raise SystemExit("正式上线检查未通过，请先处理所有“阻止上线”项目。")
    print("正式上线前数据与账号检查全部通过。")


if __name__ == "__main__":
    main()
