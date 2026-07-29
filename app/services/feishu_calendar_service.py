from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.workspace_scope import get_session_workspace
from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.calendar_sync import (
    FeishuAppointmentSync,
    FeishuCalendarBinding,
    FeishuCalendarBindingStatus,
    FeishuCalendarSyncStatus,
)
from app.models.customer import Customer
from app.models.user import User


CHINA_TIMEZONE = "Asia/Shanghai"
ACTIVE_SYNC_STATUSES = {
    FeishuCalendarSyncStatus.PENDING,
    FeishuCalendarSyncStatus.FAILED,
}


class FeishuCalendarError(RuntimeError):
    pass


class FeishuCalendarClient:
    def __init__(self) -> None:
        self.base_url = settings.feishu_api_base_url.rstrip("/")
        self._token: str | None = None

    def _tenant_access_token(self) -> str:
        if self._token:
            return self._token
        response = httpx.post(
            f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
            json={
                "app_id": settings.feishu_app_id,
                "app_secret": settings.feishu_app_secret,
            },
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0 or not payload.get("tenant_access_token"):
            raise FeishuCalendarError(
                payload.get("msg") or "获取飞书 tenant_access_token 失败。"
            )
        self._token = str(payload["tenant_access_token"])
        return self._token

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
        ignored_codes: set[int] | None = None,
    ) -> dict:
        response = httpx.request(
            method,
            f"{self.base_url}{path}",
            params=params,
            json=json,
            headers={"Authorization": f"Bearer {self._tenant_access_token()}"},
            timeout=10.0,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            response.raise_for_status()
            raise FeishuCalendarError("飞书日历接口返回了无法解析的结果。") from exc
        code = int(payload.get("code", -1))
        if ignored_codes and code in ignored_codes:
            return payload
        if not response.is_success or code != 0:
            message = payload.get("msg") or f"飞书日历接口调用失败（{code}）。"
            raise FeishuCalendarError(str(message))
        return payload

    def create_shared_calendar(self, summary: str) -> str:
        payload = self._request(
            "POST",
            "/open-apis/calendar/v4/calendars",
            json={
                "summary": summary[:255],
                "description": "由教培咨询师 AI 转化助手维护的正式邀约日历。",
                "permissions": "private",
            },
        )
        calendar_id = payload.get("data", {}).get("calendar", {}).get("calendar_id")
        if not calendar_id:
            raise FeishuCalendarError("飞书未返回共享日历编号。")
        return str(calendar_id)

    def create_event(
        self,
        calendar_id: str,
        event: dict,
        *,
        idempotency_key: str,
    ) -> str:
        payload = self._request(
            "POST",
            f"/open-apis/calendar/v4/calendars/{calendar_id}/events",
            params={
                "idempotency_key": idempotency_key,
                "user_id_type": "open_id",
            },
            json=event,
        )
        event_id = payload.get("data", {}).get("event", {}).get("event_id")
        if not event_id:
            raise FeishuCalendarError("飞书未返回日程编号。")
        return str(event_id)

    def update_event(self, calendar_id: str, event_id: str, event: dict) -> None:
        self._request(
            "PATCH",
            f"/open-apis/calendar/v4/calendars/{calendar_id}/events/{event_id}",
            params={"user_id_type": "open_id"},
            json=event,
        )

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        self._request(
            "DELETE",
            f"/open-apis/calendar/v4/calendars/{calendar_id}/events/{event_id}",
            params={"need_notification": "true"},
            ignored_codes={193001, 193003},
        )

    def add_user_attendee(
        self,
        calendar_id: str,
        event_id: str,
        open_id: str,
    ) -> dict:
        payload = self._request(
            "POST",
            f"/open-apis/calendar/v4/calendars/{calendar_id}/events/{event_id}/attendees",
            params={"user_id_type": "open_id"},
            json={
                "attendees": [
                    {
                        "type": "user",
                        "user_id": open_id,
                    }
                ],
                "need_notification": True,
            },
        )
        attendees = payload.get("data", {}).get("attendees") or []
        attendee = next(
            (
                item
                for item in attendees
                if item.get("type") == "user" and item.get("user_id") == open_id
            ),
            None,
        )
        if attendee is None:
            raise FeishuCalendarError("飞书未确认日程参与人已添加。")
        return attendee


def calendar_sync_config_status(db: Session) -> dict:
    mode = settings.feishu_calendar_mode.strip().lower()
    credentials_configured = bool(settings.feishu_app_id and settings.feishu_app_secret)
    binding = db.scalar(select(FeishuCalendarBinding).limit(1))
    counts = {
        status: int(
            db.scalar(
                select(func.count())
                .select_from(FeishuAppointmentSync)
                .where(FeishuAppointmentSync.status == status)
            )
            or 0
        )
        for status in FeishuCalendarSyncStatus
    }
    return {
        "mode": mode,
        "credentials_configured": credentials_configured,
        "live_ready": mode == "live" and credentials_configured,
        "calendar_bound": bool(
            binding
            and binding.status == FeishuCalendarBindingStatus.READY
            and binding.calendar_id
        ),
        "calendar_id": binding.calendar_id if binding else None,
        "binding_error": binding.error_message if binding else None,
        "pending": counts[FeishuCalendarSyncStatus.PENDING],
        "synced": counts[FeishuCalendarSyncStatus.SYNCED],
        "failed": counts[FeishuCalendarSyncStatus.FAILED],
    }


def queue_appointment_calendar_sync(
    db: Session,
    appointment: CustomerAppointment,
) -> FeishuAppointmentSync:
    workspace_id = get_session_workspace(db)
    sync = db.scalar(
        select(FeishuAppointmentSync).where(
            FeishuAppointmentSync.appointment_id == appointment.appointment_id
        )
    )
    if sync is None:
        sync = FeishuAppointmentSync(
            workspace_id=workspace_id,
            appointment_id=appointment.appointment_id,
        )
    sync.status = FeishuCalendarSyncStatus.PENDING
    sync.error_message = None
    db.add(sync)
    return sync


def enqueue_missing_appointment_syncs(db: Session) -> int:
    existing_ids = select(FeishuAppointmentSync.appointment_id)
    appointments = list(
        db.scalars(
            select(CustomerAppointment).where(
                CustomerAppointment.appointment_id.not_in(existing_ids)
            )
        ).all()
    )
    for appointment in appointments:
        queue_appointment_calendar_sync(db, appointment)
    db.commit()
    return len(appointments)


def list_calendar_syncs(
    db: Session,
    *,
    limit: int = 100,
) -> list[FeishuAppointmentSync]:
    return list(
        db.scalars(
            select(FeishuAppointmentSync)
            .order_by(
                FeishuAppointmentSync.updated_at.desc(),
                FeishuAppointmentSync.created_at.desc(),
            )
            .limit(limit)
        ).all()
    )


def _ensure_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _event_payload(
    appointment: CustomerAppointment,
    customer: Customer,
    consultant: User,
) -> dict:
    type_label = {
        AppointmentType.VISIT: "到访邀约",
        AppointmentType.TRIAL: "试听/测评邀约",
    }[appointment.appointment_type]
    status_label = {
        AppointmentStatus.SCHEDULED: "待进行",
        AppointmentStatus.RESCHEDULED: "已改期",
        AppointmentStatus.ARRIVED: "已到访",
        AppointmentStatus.COMPLETED: "已完成",
        AppointmentStatus.NO_SHOW: "未到访",
        AppointmentStatus.CANCELLED: "已取消",
    }[appointment.status]
    student_label = (customer.student_name or "未填写学生姓名").strip()
    start_at = _ensure_aware(appointment.scheduled_at)
    end_at = start_at + timedelta(
        minutes=max(settings.feishu_appointment_duration_minutes, 15)
    )
    description_lines = [
        f"状态：{status_label}",
        f"科目：{customer.intent_subject}",
        f"负责人：{consultant.name}",
        f"系统邀约编号：{appointment.appointment_id}",
        "请在转化助手中登记到访、试听、取消或改期结果。",
    ]
    event = {
        "summary": f"{type_label}｜{student_label}｜{status_label}",
        "description": "\n".join(description_lines),
        "need_notification": True,
        "start_time": {
            "timestamp": str(int(start_at.timestamp())),
            "timezone": CHINA_TIMEZONE,
        },
        "end_time": {
            "timestamp": str(int(end_at.timestamp())),
            "timezone": CHINA_TIMEZONE,
        },
        "visibility": "private",
        "attendee_ability": "none",
        "free_busy_status": "busy",
        "reminders": [{"minutes": 60}],
    }
    if customer.campus_name:
        event["location"] = {"name": customer.campus_name[:255]}
    return event


def _get_or_create_binding(
    db: Session,
    client: FeishuCalendarClient,
) -> FeishuCalendarBinding:
    workspace_id = get_session_workspace(db)
    binding = db.scalar(select(FeishuCalendarBinding).limit(1))
    if (
        binding
        and binding.status == FeishuCalendarBindingStatus.READY
        and binding.calendar_id
    ):
        return binding
    if binding is None:
        binding = FeishuCalendarBinding(workspace_id=workspace_id)
    try:
        binding.calendar_id = client.create_shared_calendar(
            settings.feishu_calendar_name
        )
        binding.status = FeishuCalendarBindingStatus.READY
        binding.error_message = None
        db.add(binding)
        db.commit()
        db.refresh(binding)
        return binding
    except Exception as exc:
        binding.status = FeishuCalendarBindingStatus.FAILED
        binding.error_message = str(exc)[:1000]
        db.add(binding)
        db.commit()
        raise


def _mark_failed(
    db: Session,
    sync: FeishuAppointmentSync,
    error: Exception | str,
) -> None:
    sync.status = FeishuCalendarSyncStatus.FAILED
    sync.error_message = str(error)[:1000]
    sync.attempt_count += 1
    sync.last_attempt_at = datetime.now(timezone.utc)
    db.add(sync)
    db.commit()


def process_calendar_syncs(
    db: Session,
    *,
    confirm_live: bool,
    include_failed: bool = True,
    limit: int = 100,
    appointment_ids: list[UUID] | None = None,
    client: FeishuCalendarClient | None = None,
) -> list[FeishuAppointmentSync]:
    config = calendar_sync_config_status(db)
    statuses = [FeishuCalendarSyncStatus.PENDING]
    if include_failed:
        statuses.append(FeishuCalendarSyncStatus.FAILED)
    stmt = select(FeishuAppointmentSync).where(
        FeishuAppointmentSync.status.in_(statuses)
    )
    if appointment_ids is not None:
        stmt = stmt.where(
            FeishuAppointmentSync.appointment_id.in_(appointment_ids)
        )
    syncs = list(
        db.scalars(
            stmt.order_by(FeishuAppointmentSync.updated_at.asc()).limit(limit)
        ).all()
    )
    if not confirm_live:
        return syncs
    if not config["live_ready"]:
        raise ValueError(
            "飞书日历真实同步尚未启用，请先配置权限并将 FEISHU_CALENDAR_MODE 设为 live。"
        )
    if not syncs:
        return []

    client = client or FeishuCalendarClient()
    try:
        binding = _get_or_create_binding(db, client)
    except Exception as exc:
        for sync in syncs:
            _mark_failed(db, sync, exc)
        return syncs

    for sync in syncs:
        try:
            appointment = db.get(CustomerAppointment, sync.appointment_id)
            if appointment is None:
                raise FeishuCalendarError("系统邀约已不存在。")
            customer = db.get(Customer, appointment.customer_id)
            consultant = db.get(User, appointment.consultant_id)
            if customer is None or consultant is None:
                raise FeishuCalendarError("邀约关联的客户或负责人不存在。")
            open_id = (consultant.feishu_open_id or "").strip()
            if not open_id or not open_id.startswith("ou_") or open_id.startswith("ou_demo_"):
                raise FeishuCalendarError("当前负责人尚未绑定真实飞书 open_id。")

            calendar_id = binding.calendar_id or ""
            if sync.event_id and sync.attendee_open_id != open_id:
                client.delete_event(calendar_id, sync.event_id)
                sync.event_id = None
                sync.attendee_open_id = None

            event_payload = _event_payload(appointment, customer, consultant)
            if sync.event_id:
                client.update_event(calendar_id, sync.event_id, event_payload)
            else:
                sync.event_id = client.create_event(
                    calendar_id,
                    event_payload,
                    idempotency_key=(
                        f"appointment-{appointment.appointment_id}-{open_id}"
                    ),
                )

            if sync.attendee_open_id != open_id:
                client.add_user_attendee(calendar_id, sync.event_id, open_id)
                sync.attendee_open_id = open_id

            now = datetime.now(timezone.utc)
            sync.calendar_id = calendar_id
            sync.status = FeishuCalendarSyncStatus.SYNCED
            sync.error_message = None
            sync.attempt_count += 1
            sync.last_attempt_at = now
            sync.synced_at = now
            db.add(sync)
            db.commit()
            db.refresh(sync)
        except Exception as exc:
            _mark_failed(db, sync, exc)
            db.refresh(sync)
    return syncs
