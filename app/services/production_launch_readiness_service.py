from dataclasses import dataclass

from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.db.base import Base
from app.models.system import OperationAuditLog
from app.models.user import User, UserRole, UserStatus
from app.models.workspace import (
    MembershipStatus,
    Workspace,
    WorkspaceMembership,
    WorkspaceStatus,
)
from app.services.production_bootstrap_service import DEMO_MOBILES
from app.services.system_service import collect_runtime_issues


ALLOWED_PREFLIGHT_DATA_TABLES = {
    "users",
    "workspaces",
    "workspace_memberships",
    "operation_audit_logs",
}


@dataclass(frozen=True)
class ProductionLaunchCheck:
    code: str
    name: str
    status: str
    message: str


@dataclass(frozen=True)
class ProductionLaunchReadiness:
    ready: bool
    checks: tuple[ProductionLaunchCheck, ...]


def evaluate_production_launch_readiness(
    *,
    config: Settings,
    dialect_name: str,
    users: list[User],
    table_counts: dict[str, int | None],
    audit_actions: list[str],
    workspace_ready: bool = True,
) -> ProductionLaunchReadiness:
    checks: list[ProductionLaunchCheck] = []
    production = config.app_env.strip().lower() in {"production", "prod"}
    checks.append(
        ProductionLaunchCheck(
            code="production_environment",
            name="运行环境",
            status="ok" if production else "blocking",
            message="已启用生产环境。" if production else "APP_ENV 必须设置为 production。",
        )
    )

    runtime_errors = [
        issue.name
        for issue in collect_runtime_issues(config)
        if issue.status == "error"
    ]
    checks.append(
        ProductionLaunchCheck(
            code="runtime_configuration",
            name="生产配置",
            status="blocking" if runtime_errors else "ok",
            message=(
                f"仍有不安全配置：{', '.join(runtime_errors)}。"
                if runtime_errors
                else "生产配置安全检查通过。"
            ),
        )
    )

    postgresql = dialect_name.strip().lower() == "postgresql"
    checks.append(
        ProductionLaunchCheck(
            code="postgresql_database",
            name="数据库类型",
            status="ok" if postgresql else "blocking",
            message="当前使用 PostgreSQL。" if postgresql else "正式上线不能使用 SQLite。",
        )
    )

    account_ready = (
        len(users) == 1
        and users[0].role == UserRole.ADMIN
        and users[0].status == UserStatus.ACTIVE
        and bool(users[0].password_hash)
    )
    checks.append(
        ProductionLaunchCheck(
            code="initial_admin",
            name="首个正式管理员",
            status="ok" if account_ready else "blocking",
            message=(
                "仅存在一个已启用的正式管理员。"
                if account_ready
                else "上线前必须仅存在一个已启用且已设置密码的管理员。"
            ),
        )
    )
    checks.append(
        ProductionLaunchCheck(
            code="initial_workspace",
            name="首个正式机构",
            status="ok" if workspace_ready else "blocking",
            message=(
                "首管理员已作为机构所有者加入唯一正式机构。"
                if workspace_ready
                else "必须仅有一个启用机构，且首管理员是该机构的启用所有者。"
            ),
        )
    )

    demo_accounts = [
        user
        for user in users
        if user.mobile in DEMO_MOBILES
        or (user.feishu_open_id or "").startswith("ou_demo_")
        or (user.feishu_union_id or "").startswith("on_demo_")
        or "演示" in user.name
    ]
    checks.append(
        ProductionLaunchCheck(
            code="demo_accounts",
            name="演示账号",
            status="blocking" if demo_accounts else "ok",
            message=(
                f"发现 {len(demo_accounts)} 个演示账号或模拟飞书绑定。"
                if demo_accounts
                else "未发现演示账号或模拟飞书绑定。"
            ),
        )
    )

    missing_tables = sorted(
        table_name
        for table_name, count in table_counts.items()
        if count is None
    )
    checks.append(
        ProductionLaunchCheck(
            code="schema_complete",
            name="数据表结构",
            status="blocking" if missing_tables else "ok",
            message=(
                f"缺少数据表：{', '.join(missing_tables)}。"
                if missing_tables
                else f"当前 {len(table_counts)} 张业务表均可读取。"
            ),
        )
    )

    residual_tables = {
        table_name: count
        for table_name, count in table_counts.items()
        if table_name not in ALLOWED_PREFLIGHT_DATA_TABLES
        and count is not None
        and count > 0
    }
    residual_summary = ", ".join(
        f"{table_name}={count}"
        for table_name, count in sorted(residual_tables.items())
    )
    checks.append(
        ProductionLaunchCheck(
            code="business_data_empty",
            name="业务数据清洁",
            status="blocking" if residual_tables else "ok",
            message=(
                f"发现不应带入上线的业务数据：{residual_summary}。"
                if residual_tables
                else "客户、跟进、邀约、任务、知识和通知等业务表均为空。"
            ),
        )
    )

    audit_ready = audit_actions == ["system.bootstrap_admin"]
    checks.append(
        ProductionLaunchCheck(
            code="bootstrap_audit",
            name="初始化审计",
            status="ok" if audit_ready else "blocking",
            message=(
                "仅保留首管理员初始化审计。"
                if audit_ready
                else "操作审计中存在首管理员初始化之外的记录。"
            ),
        )
    )

    return ProductionLaunchReadiness(
        ready=all(check.status == "ok" for check in checks),
        checks=tuple(checks),
    )


def inspect_production_launch_readiness(
    db: Session,
    *,
    config: Settings = settings,
) -> ProductionLaunchReadiness:
    bind = db.get_bind()
    existing_tables = set(inspect(bind).get_table_names())
    table_counts: dict[str, int | None] = {}
    for table_name, table in Base.metadata.tables.items():
        table_counts[table_name] = (
            int(db.scalar(select(func.count()).select_from(table)) or 0)
            if table_name in existing_tables
            else None
        )

    users = (
        list(db.scalars(select(User).order_by(User.created_at.asc())).all())
        if "users" in existing_tables
        else []
    )
    audit_actions = (
        list(
            db.scalars(
                select(OperationAuditLog.action).order_by(OperationAuditLog.created_at.asc())
            ).all()
        )
        if "operation_audit_logs" in existing_tables
        else []
    )
    workspace_ready = False
    if {"workspaces", "workspace_memberships"}.issubset(existing_tables) and len(users) == 1:
        workspace_rows = db.execute(
            select(WorkspaceMembership, Workspace).join(
                Workspace,
                Workspace.workspace_id == WorkspaceMembership.workspace_id,
            )
        ).all()
        workspace_ready = (
            len(workspace_rows) == 1
            and workspace_rows[0][0].user_id == users[0].user_id
            and workspace_rows[0][0].role == UserRole.ADMIN
            and workspace_rows[0][0].status == MembershipStatus.ACTIVE
            and workspace_rows[0][0].is_owner
            and workspace_rows[0][1].status == WorkspaceStatus.ACTIVE
        )
    return evaluate_production_launch_readiness(
        config=config,
        dialect_name=bind.dialect.name,
        users=users,
        table_counts=table_counts,
        audit_actions=audit_actions,
        workspace_ready=workspace_ready,
    )
