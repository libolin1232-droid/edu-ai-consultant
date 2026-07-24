from app.core.config import settings


PRODUCTION_ENVIRONMENTS = {"production", "prod"}


class DemoDataDisabledError(RuntimeError):
    pass


def ensure_demo_data_allowed() -> None:
    if settings.app_env.strip().lower() in PRODUCTION_ENVIRONMENTS:
        raise DemoDataDisabledError("生产环境禁止写入演示账号或内置示例知识。")
