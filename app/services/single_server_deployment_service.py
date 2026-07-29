from dataclasses import dataclass
from typing import Mapping

from sqlalchemy.engine import make_url

from app.core.config import Settings, settings
from app.services.system_service import (
    collect_runtime_issues,
    is_obvious_placeholder_secret,
)


@dataclass(frozen=True)
class DeploymentEnvironmentCheck:
    code: str
    name: str
    status: str
    message: str


@dataclass(frozen=True)
class SingleServerDeploymentReadiness:
    ready: bool
    checks: tuple[DeploymentEnvironmentCheck, ...]


def _check(
    *,
    code: str,
    name: str,
    valid: bool,
    ok_message: str,
    error_message: str,
) -> DeploymentEnvironmentCheck:
    return DeploymentEnvironmentCheck(
        code=code,
        name=name,
        status="ok" if valid else "blocking",
        message=ok_message if valid else error_message,
    )


def evaluate_single_server_deployment_environment(
    *,
    config: Settings,
    environment: Mapping[str, str],
) -> SingleServerDeploymentReadiness:
    checks: list[DeploymentEnvironmentCheck] = []
    production = config.app_env.strip().lower() in {"production", "prod"}
    checks.append(
        _check(
            code="production_environment",
            name="运行环境",
            valid=production,
            ok_message="已启用生产环境。",
            error_message="APP_ENV 必须设置为 production。",
        )
    )

    runtime_errors = [
        issue.name
        for issue in collect_runtime_issues(config)
        if issue.status == "error"
    ]
    checks.append(
        _check(
            code="runtime_configuration",
            name="生产安全配置",
            valid=not runtime_errors,
            ok_message="登录密钥、调试模式和数据库类型检查通过。",
            error_message=(
                f"仍有不安全配置：{', '.join(runtime_errors)}。"
                if runtime_errors
                else "生产安全配置未通过。"
            ),
        )
    )

    database_user = environment.get("POSTGRES_USER", "").strip()
    database_name = environment.get("POSTGRES_DB", "").strip()
    database_password = environment.get("POSTGRES_PASSWORD", "")
    credentials_ready = (
        bool(database_user)
        and bool(database_name)
        and len(database_password) >= 24
        and not is_obvious_placeholder_secret(database_password)
    )
    checks.append(
        _check(
            code="database_credentials",
            name="数据库账号",
            valid=credentials_ready,
            ok_message="数据库名称、账号和高强度密码已配置。",
            error_message="数据库名称、账号不能为空，密码需至少 24 位且不能保留示例占位值。",
        )
    )

    connection_matches = False
    try:
        database_url = make_url(config.database_url)
        connection_matches = (
            database_url.get_backend_name() == "postgresql"
            and database_url.host == "db"
            and (database_url.port or 5432) == 5432
            and database_url.username == database_user
            and database_url.database == database_name
            and database_url.password == database_password
        )
    except Exception:
        connection_matches = False
    checks.append(
        _check(
            code="database_connection_alignment",
            name="数据库连接对应关系",
            valid=connection_matches,
            ok_message="应用连接与同机 PostgreSQL 配置一致。",
            error_message="DATABASE_URL 必须指向 Compose 内的 db 服务，并与数据库账号配置一致。",
        )
    )

    ai_disabled = config.ai_model_provider.strip().lower() == "disabled"
    checks.append(
        _check(
            code="ai_disabled",
            name="AI 模型",
            valid=ai_disabled,
            ok_message="首发环境未启用外部 AI 模型。",
            error_message="首发前必须保持 AI_MODEL_PROVIDER=disabled，待单独确认后再接入。",
        )
    )

    feishu_preview = config.feishu_notification_mode.strip().lower() == "preview"
    checks.append(
        _check(
            code="feishu_preview",
            name="飞书通知",
            valid=feishu_preview,
            ok_message="首发初始化阶段使用安全预览模式。",
            error_message="首次初始化应保持 FEISHU_NOTIFICATION_MODE=preview，正式联调后再开启发送。",
        )
    )

    feishu_calendar_disabled = config.feishu_calendar_mode.strip().lower() == "disabled"
    checks.append(
        _check(
            code="feishu_calendar_disabled",
            name="飞书日历",
            valid=feishu_calendar_disabled,
            ok_message="首发初始化阶段未启用真实日历同步。",
            error_message="首次初始化应保持 FEISHU_CALENDAR_MODE=disabled，权限验收后再开启同步。",
        )
    )

    return SingleServerDeploymentReadiness(
        ready=all(check.status == "ok" for check in checks),
        checks=tuple(checks),
    )


def inspect_single_server_deployment_environment(
    environment: Mapping[str, str],
    *,
    config: Settings = settings,
) -> SingleServerDeploymentReadiness:
    return evaluate_single_server_deployment_environment(
        config=config,
        environment=environment,
    )
