import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.workspace_scope import get_session_workspace
from app.models.appointment import AppointmentStatus, CustomerAppointment
from app.models.customer import Customer
from app.models.notification import NotificationDelivery, NotificationScene, NotificationStatus
from app.models.user import User, UserRole, UserStatus
from app.services.dashboard_service import get_manager_dashboard
from app.services.task_service import build_task_center
from app.services.workspace_service import list_active_workspace_users


MANAGER_ROLES = {UserRole.PRINCIPAL, UserRole.CONSULTANT_MANAGER, UserRole.ADMIN}
CHINA_TZ = timezone(timedelta(hours=8))


@dataclass
class NotificationCandidate:
    scene: NotificationScene
    recipient: User
    title: str
    content: str
    source_type: str | None
    source_id: str | None
    dedupe_key: str
    action_path: str | None = None
    action_label: str = "打开处理页面"

    @property
    def blocked_reason(self) -> str | None:
        open_id = (self.recipient.feishu_open_id or "").strip()
        if not open_id:
            return "该账号尚未绑定飞书 open_id"
        if not open_id.startswith("ou_") or open_id.startswith("ou_demo_"):
            return "当前绑定的是演示 open_id，不能真实发送"
        return None


class FeishuMessageClient:
    def __init__(self) -> None:
        self.base_url = settings.feishu_api_base_url.rstrip("/")
        self._token: str | None = None

    def _tenant_access_token(self) -> str:
        if self._token:
            return self._token
        response = httpx.post(
            f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret},
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0 or not payload.get("tenant_access_token"):
            raise RuntimeError(payload.get("msg") or "获取飞书 tenant_access_token 失败")
        self._token = str(payload["tenant_access_token"])
        return self._token

    def _send_message(self, open_id: str, message_type: str, content: dict) -> str | None:
        token = self._tenant_access_token()
        response = httpx.post(
            f"{self.base_url}/open-apis/im/v1/messages",
            params={"receive_id_type": "open_id"},
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": open_id,
                "msg_type": message_type,
                "content": json.dumps(content, ensure_ascii=False),
            },
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise RuntimeError(payload.get("msg") or "飞书消息发送失败")
        return payload.get("data", {}).get("message_id")

    def send_text(self, open_id: str, content: str) -> str | None:
        return self._send_message(open_id, "text", {"text": content})

    def send_interactive(self, open_id: str, card: dict) -> str | None:
        return self._send_message(open_id, "interactive", card)


def _public_base_url() -> str | None:
    explicit_base = (settings.app_public_base_url or "").strip()
    source_url = explicit_base or (settings.feishu_oauth_redirect_uri or "").strip()
    if not source_url:
        return None
    parsed = urlsplit(source_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if explicit_base:
        return explicit_base.rstrip("/")
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")


def _action_base_url() -> str | None:
    base_url = _public_base_url()
    if not base_url:
        return None
    parsed = urlsplit(base_url)
    if parsed.scheme != "https":
        return None
    if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return None
    return base_url


def _candidate_action_url(candidate: NotificationCandidate) -> str | None:
    base_url = _action_base_url()
    if not base_url or not candidate.action_path:
        return None
    return f"{base_url}/{candidate.action_path.lstrip('/')}"


def build_notification_card(candidate: NotificationCandidate) -> dict | None:
    action_url = _candidate_action_url(candidate)
    if not action_url:
        return None
    content_lines = candidate.content.splitlines()
    if content_lines and content_lines[0].startswith("【"):
        content_lines = content_lines[1:]
    body = "\n".join(content_lines).strip()
    header_template = {
        NotificationScene.OVERDUE_FOLLOWUP: "red",
        NotificationScene.APPOINTMENT_REMINDER: "blue",
        NotificationScene.APPOINTMENT_RECOVERY: "orange",
        NotificationScene.MANAGER_DAILY_REPORT: "green",
    }[candidate.scene]
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": header_template,
            "title": {"tag": "plain_text", "content": candidate.title},
        },
        "elements": [
            {"tag": "markdown", "content": body},
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": candidate.action_label},
                        "type": "primary",
                        "url": action_url,
                    }
                ],
            },
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": "任务完成以系统中的业务记录为准，避免误关闭和重复跟进。",
                    }
                ],
            },
        ],
    }


def notification_config_status() -> dict:
    mode = settings.feishu_notification_mode.strip().lower()
    credentials_configured = bool(settings.feishu_app_id and settings.feishu_app_secret)
    return {
        "mode": mode,
        "credentials_configured": credentials_configured,
        "live_ready": mode == "live" and credentials_configured,
        "bot_setup_required": True,
        "interactive_cards_ready": _action_base_url() is not None,
    }


def _active_consultants(db: Session) -> list[User]:
    return list_active_workspace_users(
        db,
        workspace_id=get_session_workspace(db),
        roles={UserRole.CONSULTANT},
    )


def _overdue_candidates(db: Session, now: datetime) -> list[NotificationCandidate]:
    candidates = []
    local_date = now.astimezone(CHINA_TZ).date().isoformat()
    for consultant in _active_consultants(db):
        tasks = [item for item in build_task_center(db, consultant).items if item.task_type == "overdue_followup"]
        if not tasks:
            continue
        names = "、".join(item.parent_name for item in tasks[:3])
        remainder = f"等 {len(tasks)} 位家长" if len(tasks) > 3 else ""
        content = (
            f"【逾期跟进提醒】\n{consultant.name}，你有 {len(tasks)} 个客户已超过计划跟进时间。\n"
            f"优先处理：{names}{remainder}\n请进入任务中心完成联系，并更新下一步动作和下次跟进时间。"
        )
        candidates.append(
            NotificationCandidate(
                scene=NotificationScene.OVERDUE_FOLLOWUP,
                recipient=consultant,
                title="逾期跟进提醒",
                content=content,
                source_type="task_center",
                source_id=None,
                dedupe_key=f"overdue:{consultant.user_id}:{local_date}",
                action_path="/task-center?filter=overdue_followup",
                action_label="处理逾期任务",
            )
        )
    return candidates


def _appointment_reminder_candidates(db: Session, now: datetime) -> list[NotificationCandidate]:
    end_at = now + timedelta(hours=24)
    rows = db.execute(
        select(CustomerAppointment, Customer, User)
        .join(Customer, Customer.customer_id == CustomerAppointment.customer_id)
        .join(User, User.user_id == CustomerAppointment.consultant_id)
        .where(
            CustomerAppointment.status == AppointmentStatus.SCHEDULED,
            CustomerAppointment.scheduled_at >= now,
            CustomerAppointment.scheduled_at <= end_at,
            Customer.is_deleted.is_(False),
            User.status == UserStatus.ACTIVE,
        )
        .order_by(CustomerAppointment.scheduled_at.asc())
    ).all()
    candidates = []
    for appointment, customer, consultant in rows:
        local_time = appointment.scheduled_at
        if local_time.tzinfo is None:
            local_time = local_time.replace(tzinfo=timezone.utc)
        local_time = local_time.astimezone(CHINA_TZ)
        kind = "到访" if appointment.appointment_type.value == "visit" else "试听"
        parent_label = customer.parent_name.strip()
        if not parent_label.endswith("家长"):
            parent_label = f"{parent_label}家长"
        content = (
            f"【邀约提醒】\n{consultant.name}，{parent_label}将在 "
            f"{local_time.strftime('%m月%d日 %H:%M')} 进行{kind}。\n"
            "请提前确认家长、学生和接待安排；完成后及时在日历登记结果。"
        )
        candidates.append(
            NotificationCandidate(
                scene=NotificationScene.APPOINTMENT_REMINDER,
                recipient=consultant,
                title=f"{kind}前提醒",
                content=content,
                source_type="appointment",
                source_id=str(appointment.appointment_id),
                dedupe_key=f"appointment:{appointment.appointment_id}:{appointment.scheduled_at.isoformat()}",
                action_path="/followup-calendar",
                action_label="查看邀约日历",
            )
        )
    return candidates


def _recovery_candidates(db: Session, now: datetime) -> list[NotificationCandidate]:
    candidates = []
    local_date = now.astimezone(CHINA_TZ).date().isoformat()
    for consultant in _active_consultants(db):
        tasks = [item for item in build_task_center(db, consultant).items if item.task_type == "appointment_recovery"]
        if not tasks:
            continue
        names = "、".join(item.parent_name for item in tasks[:3])
        content = (
            f"【邀约挽回提醒】\n{consultant.name}，你有 {len(tasks)} 个爽约、取消或改期客户待处理。\n"
            f"优先确认：{names}\n请记录真实原因，重新约定时间或调整转化策略，并关闭对应任务。"
        )
        candidates.append(
            NotificationCandidate(
                scene=NotificationScene.APPOINTMENT_RECOVERY,
                recipient=consultant,
                title="邀约异常挽回提醒",
                content=content,
                source_type="task_center",
                source_id=None,
                dedupe_key=f"recovery:{consultant.user_id}:{local_date}",
                action_path="/task-center?filter=appointment_recovery",
                action_label="处理邀约挽回",
            )
        )
    return candidates


def _manager_report_candidates(db: Session, current_user: User, now: datetime) -> list[NotificationCandidate]:
    managers = list_active_workspace_users(
        db,
        workspace_id=get_session_workspace(db),
        roles=MANAGER_ROLES,
    )
    report = get_manager_dashboard(db, current_user)
    local_date = now.astimezone(CHINA_TZ).date().isoformat()
    high_risk = sum(item["risk_level"] == "high" for item in report["items"])
    content = (
        f"【咨询团队日报 {local_date}】\n"
        f"咨询师 {report['total_consultants']} 人，活跃客户 {report['active_customers']} 人；"
        f"当前任务 {report['total_tasks']} 项，其中逾期 {report['overdue_tasks']} 项；"
        f"邀约挽回 {report['appointment_recovery_count']} 项，高风险咨询师 {high_risk} 人。\n"
        "请进入主管看板查看明细并安排当日辅导。"
    )
    return [
        NotificationCandidate(
            scene=NotificationScene.MANAGER_DAILY_REPORT,
            recipient=manager,
            title="咨询团队日报",
            content=content,
            source_type="manager_dashboard",
            source_id=None,
            dedupe_key=f"manager-report:{manager.user_id}:{local_date}",
            action_path="/manager-dashboard",
            action_label="打开主管看板",
        )
        for manager in managers
    ]


def build_notification_candidates(
    db: Session,
    current_user: User,
    scenes: list[NotificationScene],
    now: datetime | None = None,
) -> list[NotificationCandidate]:
    now = now or datetime.now(timezone.utc)
    builders = {
        NotificationScene.OVERDUE_FOLLOWUP: lambda: _overdue_candidates(db, now),
        NotificationScene.APPOINTMENT_REMINDER: lambda: _appointment_reminder_candidates(db, now),
        NotificationScene.APPOINTMENT_RECOVERY: lambda: _recovery_candidates(db, now),
        NotificationScene.MANAGER_DAILY_REPORT: lambda: _manager_report_candidates(db, current_user, now),
    }
    candidates = []
    for scene in dict.fromkeys(scenes):
        candidates.extend(builders[scene]())
    return candidates


def build_due_notification_candidates(
    db: Session,
    current_user: User,
    now: datetime | None = None,
) -> list[NotificationCandidate]:
    now = now or datetime.now(timezone.utc)
    scenes = [
        NotificationScene.OVERDUE_FOLLOWUP,
        NotificationScene.APPOINTMENT_REMINDER,
        NotificationScene.APPOINTMENT_RECOVERY,
    ]
    if now.astimezone(CHINA_TZ).hour >= 9:
        scenes.append(NotificationScene.MANAGER_DAILY_REPORT)
    candidates = build_notification_candidates(db, current_user, scenes, now=now)
    sendable = [candidate for candidate in candidates if candidate.blocked_reason is None]
    if not sendable:
        return []
    sent_keys = set(
        db.scalars(
            select(NotificationDelivery.dedupe_key).where(
                NotificationDelivery.dedupe_key.in_([item.dedupe_key for item in sendable]),
                NotificationDelivery.status == NotificationStatus.SENT,
            )
        ).all()
    )
    return [candidate for candidate in sendable if candidate.dedupe_key not in sent_keys]


def candidate_to_dict(candidate: NotificationCandidate) -> dict:
    blocked_reason = candidate.blocked_reason
    action_url = _candidate_action_url(candidate)
    return {
        "scene": candidate.scene,
        "recipient_user_id": candidate.recipient.user_id,
        "recipient_name": candidate.recipient.name,
        "recipient_open_id": candidate.recipient.feishu_open_id,
        "title": candidate.title,
        "content": candidate.content,
        "source_type": candidate.source_type,
        "source_id": candidate.source_id,
        "dedupe_key": candidate.dedupe_key,
        "can_send": blocked_reason is None,
        "blocked_reason": blocked_reason,
        "message_type": "interactive" if action_url else "text",
        "action_url": action_url,
    }


def dispatch_notifications(
    db: Session,
    candidates: list[NotificationCandidate],
    confirm_live: bool,
    client: FeishuMessageClient | None = None,
) -> list[NotificationDelivery]:
    config = notification_config_status()
    if confirm_live and not config["live_ready"]:
        raise ValueError("真实发送尚未启用，请先配置飞书凭证并将通知模式设为 live。")
    client = client or FeishuMessageClient()
    deliveries = []
    for candidate in candidates:
        delivery = NotificationDelivery(
            scene=candidate.scene,
            recipient_user_id=candidate.recipient.user_id,
            recipient_open_id=candidate.recipient.feishu_open_id,
            title=candidate.title,
            content=candidate.content,
            status=NotificationStatus.PREVIEW,
            source_type=candidate.source_type,
            source_id=candidate.source_id,
            dedupe_key=candidate.dedupe_key,
        )
        if confirm_live:
            already_sent = db.scalar(
                select(NotificationDelivery).where(
                    NotificationDelivery.dedupe_key == candidate.dedupe_key,
                    NotificationDelivery.status == NotificationStatus.SENT,
                )
            )
            if already_sent:
                delivery.status = NotificationStatus.SKIPPED
                delivery.error_message = "相同通知已发送，本次自动去重。"
            elif candidate.blocked_reason:
                delivery.status = NotificationStatus.SKIPPED
                delivery.error_message = candidate.blocked_reason
            else:
                try:
                    card = build_notification_card(candidate)
                    if card:
                        delivery.response_message_id = client.send_interactive(
                            candidate.recipient.feishu_open_id or "",
                            card,
                        )
                    else:
                        delivery.response_message_id = client.send_text(
                            candidate.recipient.feishu_open_id or "",
                            candidate.content,
                        )
                    delivery.status = NotificationStatus.SENT
                    delivery.sent_at = datetime.now(timezone.utc)
                    time.sleep(0.22)
                except Exception as exc:  # The provider error is retained for operational retry.
                    delivery.status = NotificationStatus.FAILED
                    delivery.error_message = str(exc)[:1000]
        db.add(delivery)
        deliveries.append(delivery)
    db.commit()
    for delivery in deliveries:
        db.refresh(delivery)
    return deliveries


def list_notification_deliveries(db: Session, limit: int = 100) -> list[NotificationDelivery]:
    return list(
        db.scalars(
            select(NotificationDelivery)
            .order_by(NotificationDelivery.created_at.desc())
            .limit(limit)
        ).all()
    )
