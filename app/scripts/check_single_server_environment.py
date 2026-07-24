import os

from app.services.single_server_deployment_service import (
    inspect_single_server_deployment_environment,
)


def main() -> None:
    result = inspect_single_server_deployment_environment(os.environ)
    for check in result.checks:
        marker = "通过" if check.status == "ok" else "阻止启动"
        print(f"[{marker}] {check.name}：{check.message}")
    if not result.ready:
        raise SystemExit("单服务器生产配置检查未通过，请先处理所有“阻止启动”项目。")
    print("单服务器生产配置检查全部通过。")


if __name__ == "__main__":
    main()
