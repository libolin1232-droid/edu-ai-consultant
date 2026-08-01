import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.db.session import SessionLocal
from app.models.system import OperationAuditLog, SystemErrorLog

logger = logging.getLogger(__name__)

PLACEHOLDER_SECRET_MARKERS = (
    "change-me",
    "replace-with",
    "replace_",
    "replace-",
    "your-secret",
    "example-secret",
)


@dataclass(frozen=True)
class RuntimeIssue:
    code: str
    name: str
    status: str
    message: str


def is_obvious_placeholder_secret(value: str) -> bool:
    normalized = value.strip().lower()
    return not normalized or any(
        marker in normalized for marker in PLACEHOLDER_SECRET_MARKERS
    )


def collect_runtime_issues(config: Settings) -> list[RuntimeIssue]:
    production = config.app_env.strip().lower() in {"production", "prod"}
    unsafe_status = "error" if production else "warning"
    issues: list[RuntimeIssue] = []

    if len(config.secret_key) < 32 or is_obvious_placeholder_secret(config.secret_key):
        issues.append(
            RuntimeIssue(
                code="default_secret",
                name="登录密钥",
                status=unsafe_status,
                message="登录密钥仍为默认值或长度不足，正式上线前必须更换。",
            )
        )
    if config.app_debug:
        issues.append(
            RuntimeIssue(
                code="debug_enabled",
                name="调试模式",
                status=unsafe_status,
                message="调试模式已开启，正式上线前必须关闭。",
            )
        )
    if config.database_url.lower().startswith("sqlite"):
        issues.append(
            RuntimeIssue(
                code="sqlite_database",
                name="数据库",
                status=unsafe_status,
                message="当前使用本地 SQLite，正式多人使用前应迁移到 PostgreSQL。",
            )
        )

    feishu_mode = config.feishu_notification_mode.strip().lower()
    if feishu_mode not in {"preview", "live"}:
        issues.append(
            RuntimeIssue(
                code="invalid_feishu_mode",
                name="飞书通知",
                status=unsafe_status,
                message="飞书通知模式无效，只允许 preview 或 live。",
            )
        )
    elif feishu_mode == "live" and not (config.feishu_app_id and config.feishu_app_secret):
        issues.append(
            RuntimeIssue(
                code="incomplete_feishu_config",
                name="飞书通知",
                status=unsafe_status,
                message="飞书真实发送已开启，但应用凭证不完整。",
            )
        )
    bitable_mode = config.feishu_bitable_mode.strip().lower()
    if bitable_mode not in {"disabled", "live"}:
        issues.append(
            RuntimeIssue(
                code="invalid_feishu_bitable_mode",
                name="飞书多维表格",
                status=unsafe_status,
                message="飞书多维表格模式无效，只允许 disabled 或 live。",
            )
        )
    elif bitable_mode == "live" and not (
        config.feishu_app_id and config.feishu_app_secret
    ):
        issues.append(
            RuntimeIssue(
                code="incomplete_feishu_bitable_config",
                name="飞书多维表格",
                status=unsafe_status,
                message="飞书多维表格真实同步已开启，但应用凭证不完整。",
            )
        )
    if config.feishu_oauth_redirect_uri and not (
        config.feishu_app_id and config.feishu_app_secret
    ):
        issues.append(
            RuntimeIssue(
                code="incomplete_feishu_oauth_config",
                name="飞书免登",
                status=unsafe_status,
                message="已配置飞书回调地址，但应用凭证不完整。",
            )
        )
    if (
        production
        and config.feishu_direct_login_enabled
    ):
        issues.append(
            RuntimeIssue(
                code="unsafe_feishu_direct_login",
                name="飞书免登",
                status="error",
                message="正式环境禁止使用 open_id 或 union_id 直接换取登录态。",
            )
        )

    ai_provider = config.ai_model_provider.strip().lower()
    if ai_provider not in {"disabled", "moonshot", "kimi"}:
        issues.append(
            RuntimeIssue(
                code="unsupported_ai_provider",
                name="AI 模型",
                status=unsafe_status,
                message="AI 模型服务商无效，当前只支持 disabled 或 moonshot。",
            )
        )
    elif ai_provider in {"moonshot", "kimi"}:
        if not config.ai_model_name or not config.moonshot_api_key:
            issues.append(
                RuntimeIssue(
                    code="incomplete_ai_config",
                    name="AI 模型",
                    status=unsafe_status,
                    message="月之暗面模型已开启，但模型名称或 API 密钥尚未配置。",
                )
            )
        if config.moonshot_api_base_url.rstrip("/") != "https://api.moonshot.cn/v1":
            issues.append(
                RuntimeIssue(
                    code="unsafe_ai_base_url",
                    name="AI 模型",
                    status=unsafe_status,
                    message="月之暗面接口地址不是官方地址，请检查配置。",
                )
            )
        if (
            config.ai_model_retry_cooldown_seconds < 0
            or config.ai_model_daily_request_limit < 1
            or config.ai_model_daily_token_limit < 1
        ):
            issues.append(
                RuntimeIssue(
                    code="invalid_ai_usage_limits",
                    name="AI 模型",
                    status=unsafe_status,
                    message="AI 调用冷却、每日次数或 Token 保护配置无效。",
                )
            )
    return issues


def validate_runtime_config(config: Settings) -> None:
    errors = [issue.code for issue in collect_runtime_issues(config) if issue.status == "error"]
    if errors:
        raise RuntimeError(f"生产环境配置检查未通过：{', '.join(errors)}")


def build_system_status(db: Session, config: Settings = settings) -> dict:
    checks: list[dict[str, str]] = []
    try:
        db.execute(text("SELECT 1"))
        checks.append({"code": "database_connection", "name": "数据库连接", "status": "ok", "message": "数据库连接正常。"})
    except Exception:
        checks.append(
            {
                "code": "database_connection",
                "name": "数据库连接",
                "status": "error",
                "message": "数据库连接失败，请查看错误记录。",
            }
        )

    checks.extend(
        {
            "code": issue.code,
            "name": issue.name,
            "status": issue.status,
            "message": issue.message,
        }
        for issue in collect_runtime_issues(config)
    )
    if not any(check["name"] == "飞书通知" for check in checks):
        mode_name = "真实发送" if config.feishu_notification_mode.lower() == "live" else "安全预览"
        checks.append({"code": "feishu_config", "name": "飞书通知", "status": "ok", "message": f"飞书通知处于{mode_name}模式，配置完整。"})
    if not any(check["name"] == "AI 模型" for check in checks):
        if config.ai_model_provider.lower() == "disabled":
            checks.append(
                {
                    "code": "ai_rules_only",
                    "name": "AI 模型",
                    "status": "warning",
                    "message": "当前使用规则与知识库建议，外部模型尚未启用。",
                }
            )
        else:
            checks.append({"code": "ai_config", "name": "AI 模型", "status": "ok", "message": "外部 AI 模型配置完整。"})

    statuses = {check["status"] for check in checks}
    overall_status = "error" if "error" in statuses else "warning" if "warning" in statuses else "ok"
    return {
        "overall_status": overall_status,
        "environment": config.app_env,
        "generated_at": datetime.now(timezone.utc),
        "checks": checks,
    }


def add_audit_log(
    db: Session,
    *,
    action: str,
    entity_type: str,
    actor_id: UUID | None,
    summary: str,
    entity_id: UUID | str | None = None,
    details: dict | None = None,
) -> OperationAuditLog:
    audit = OperationAuditLog(
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        actor_id=actor_id,
        summary=summary,
        details=details or {},
    )
    db.add(audit)
    return audit


def record_system_error_safely(
    *,
    request_id: str,
    method: str,
    path: str,
    actor_id: UUID | None,
    error_type: str,
) -> UUID:
    error_id = uuid4()
    db = SessionLocal()
    try:
        db.add(
            SystemErrorLog(
                error_id=error_id,
                request_id=request_id,
                method=method[:10],
                path=path[:300],
                status_code=500,
                actor_id=actor_id,
                error_type=error_type[:120],
                safe_message="系统处理请求时发生未处理异常。",
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.error("Failed to persist system error %s", error_id)
    finally:
        db.close()
    return error_id
