from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.conversion import ConversionOutcomeStatus, CustomerConversionOutcome
from app.models.customer import Customer, CustomerStage
from app.models.followup import CustomerFollowup
from app.services.customer_profile_service import analyze_customer_profile


TERMINAL_STAGES = {CustomerStage.WON, CustomerStage.LOST, CustomerStage.PAUSED}
ACTIVE_STAGES = set(CustomerStage) - TERMINAL_STAGES
OUTCOME_TO_STAGE = {
    ConversionOutcomeStatus.WON: CustomerStage.WON,
    ConversionOutcomeStatus.LOST: CustomerStage.LOST,
    ConversionOutcomeStatus.PAUSED: CustomerStage.PAUSED,
}
FOLLOWUP_ISSUE_TYPES = {
    "no_followup",
    "missing_summary",
    "missing_next_action",
    "missing_next_followup",
}


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _customer_name(customer: Customer) -> str:
    return customer.student_name or f"{customer.parent_name}家长"


def _issue(
    customer: Customer,
    issue_type: str,
    severity: str,
    title: str,
    detail: str,
    action: str,
    last_followup_at: datetime | None = None,
) -> dict:
    return {
        "issue_type": issue_type,
        "severity": severity,
        "customer_id": customer.customer_id,
        "customer_name": _customer_name(customer),
        "owner_id": customer.owner_id,
        "title": title,
        "detail": detail,
        "action": action,
        "customer_stage": customer.current_stage.value,
        "last_followup_at": last_followup_at,
    }


def analyze_data_quality(
    db: Session,
    owner_id: UUID | None = None,
    stale_days: int = 14,
) -> dict:
    now = datetime.now(timezone.utc)
    customer_stmt = select(Customer).where(Customer.is_deleted.is_(False))
    if owner_id:
        customer_stmt = customer_stmt.where(Customer.owner_id == owner_id)
    customers = db.scalars(customer_stmt.order_by(Customer.updated_at.desc())).all()
    customer_ids = [customer.customer_id for customer in customers]
    outcomes_by_customer = {
        outcome.customer_id: outcome
        for outcome in db.scalars(
            select(CustomerConversionOutcome).where(
                CustomerConversionOutcome.customer_id.in_(customer_ids)
            )
        ).all()
    } if customer_ids else {}
    latest_followups: dict[UUID, CustomerFollowup] = {}
    if customer_ids:
        followups = db.scalars(
            select(CustomerFollowup)
            .where(CustomerFollowup.customer_id.in_(customer_ids))
            .order_by(CustomerFollowup.followup_time.desc())
        ).all()
        for followup in followups:
            latest_followups.setdefault(followup.customer_id, followup)

    issues: list[dict] = []
    for customer in customers:
        outcome = outcomes_by_customer.get(customer.customer_id)
        latest_followup = latest_followups.get(customer.customer_id)
        last_followup_at = latest_followup.followup_time if latest_followup else None

        if customer.current_stage in TERMINAL_STAGES and not outcome:
            issues.append(
                _issue(
                    customer,
                    "missing_outcome",
                    "high",
                    "客户已结束转化但未登记结果",
                    "客户阶段已经是成交、流失或暂缓，但没有对应的结果档案。",
                    "进入客户详情补充成交、流失或暂缓信息。",
                    last_followup_at,
                )
            )
        elif outcome and OUTCOME_TO_STAGE[outcome.status] != customer.current_stage:
            issues.append(
                _issue(
                    customer,
                    "outcome_stage_mismatch",
                    "high",
                    "客户阶段与结果档案不一致",
                    f"当前阶段为 {customer.current_stage.value}，结果档案为 {outcome.status.value}。",
                    "进入客户详情核对并重新保存正确结果。",
                    last_followup_at,
                )
            )

        if customer.current_stage not in ACTIVE_STAGES:
            continue

        profile = analyze_customer_profile(customer)
        if profile["missing_count"]:
            missing_labels = "、".join(item["label"] for item in profile["missing_fields"])
            issues.append(
                _issue(
                    customer,
                    "missing_profile",
                    "medium",
                    "客户关键资料待补充",
                    f"当前阶段建议补充：{missing_labels}。",
                    "进入客户详情补充资料，保存后完整度和问题清单会同步更新。",
                    last_followup_at,
                )
            )

        if not latest_followup:
            created_at = _utc_datetime(customer.created_at)
            if (now - created_at).days >= 3:
                issues.append(
                    _issue(
                        customer,
                        "no_followup",
                        "high",
                        "新客户长期没有跟进记录",
                        "客户创建已满 3 天，仍没有任何跟进记录。",
                        "进入跟进工作台完成首次有效沟通。",
                    )
                )
            continue

        if not (latest_followup.communication_summary or "").strip():
            issues.append(
                _issue(
                    customer,
                    "missing_summary",
                    "medium",
                    "最近跟进缺少沟通摘要",
                    "最近一次跟进没有填写沟通摘要，后续接手和复盘难以了解关键信息。",
                    "进入客户详情核对记录，下一次跟进补充清晰摘要。",
                    last_followup_at,
                )
            )
        if not (latest_followup.next_action or "").strip():
            issues.append(
                _issue(
                    customer,
                    "missing_next_action",
                    "high",
                    "最近跟进缺少下一步动作",
                    "跟进记录没有明确下一步要做什么。",
                    "进入跟进工作台补充下一步动作和执行时间。",
                    last_followup_at,
                )
            )
        if not latest_followup.next_followup_at:
            issues.append(
                _issue(
                    customer,
                    "missing_next_followup",
                    "high",
                    "最近跟进缺少下次时间",
                    "跟进记录没有安排下次联系时间，客户容易被遗漏。",
                    "进入跟进工作台安排下次跟进。",
                    last_followup_at,
                )
            )

        followup_at = _utc_datetime(latest_followup.followup_time)
        if (
            (now - followup_at).days >= stale_days
            and latest_followup.stage_at_followup == customer.current_stage
        ):
            issues.append(
                _issue(
                    customer,
                    "stale_stage",
                    "medium",
                    "客户阶段长期没有推进",
                    f"最近 {stale_days} 天没有新的跟进或阶段变化。",
                    "核对客户真实状态，继续跟进或登记最终结果。",
                    last_followup_at,
                )
            )

    severity_order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(
        key=lambda item: (
            severity_order[item["severity"]],
            _utc_datetime(item["last_followup_at"]).timestamp() if item["last_followup_at"] else 0,
        )
    )
    affected_customer_ids = {item["customer_id"] for item in issues}
    summary = {
        "total_issue_count": len(issues),
        "high_issue_count": sum(1 for item in issues if item["severity"] == "high"),
        "affected_customer_count": len(affected_customer_ids),
        "missing_outcome_count": sum(1 for item in issues if item["issue_type"] == "missing_outcome"),
        "followup_quality_count": sum(1 for item in issues if item["issue_type"] in FOLLOWUP_ISSUE_TYPES),
        "stale_stage_count": sum(1 for item in issues if item["issue_type"] == "stale_stage"),
        "profile_quality_count": sum(1 for item in issues if item["issue_type"] == "missing_profile"),
    }
    return {
        "generated_at": now,
        "stale_days": stale_days,
        "summary": summary,
        "issues": issues,
    }
