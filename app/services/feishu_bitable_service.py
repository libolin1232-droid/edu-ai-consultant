import hashlib
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.workspace_scope import get_session_workspace
from app.models.appointment import AppointmentStatus, AppointmentType, CustomerAppointment
from app.models.bitable_sync import (
    FeishuBitableBinding,
    FeishuBitableBindingStatus,
)
from app.models.customer import Customer, CustomerStage
from app.models.followup import CustomerFollowup
from app.models.user import User
from app.schemas.bitable_sync import (
    BitableFieldSpec,
    BitableProjectionPreview,
    BitableProjectionTable,
    BitableTableSyncResult,
)
from app.services.feishu_bitable_client import (
    FeishuBitableClient,
    FeishuBitableError,
)
from app.services.system_service import add_audit_log
from app.services.task_service import build_task_center


CHINA_TZ = timezone(timedelta(hours=8))
MAX_PROJECTION_RECORDS = 500

EXCLUDED_FIELDS = [
    "家长姓名",
    "学生姓名",
    "手机号",
    "微信号",
    "当前学校",
    "当前成绩",
    "学习情况原文",
    "抗拒点",
    "沟通记录",
    "AI 建议原文",
    "下一步动作自由文本",
    "邀约备注",
]

BITABLE_TABLE_ID_FIELDS = {
    "customer_progress": "customer_table_id",
    "formal_appointments": "appointment_table_id",
    "task_risks": "task_table_id",
}

GENERATED_TEST_FIELDS = {"单选", "日期", "附件", "隐私说明"}

STAGE_LABELS = {
    CustomerStage.NEW_LEAD: "新线索",
    CustomerStage.FIRST_CONTACT: "首次接触",
    CustomerStage.CONTACTED_WAIT_INVITE: "待邀约",
    CustomerStage.CONTACTED_WAIT_TRIAL: "已沟通待试听",
    CustomerStage.INVITED_WAIT_VISIT: "待到访",
    CustomerStage.VISITED_WAIT_TRIAL: "待试听",
    CustomerStage.TRIAL_WAIT_PLAN: "待方案",
    CustomerStage.QUOTED_WAIT_CLOSE: "待成交",
    CustomerStage.WON: "已成交",
    CustomerStage.PAUSED: "暂缓",
    CustomerStage.LOST: "已流失",
}

APPOINTMENT_TYPE_LABELS = {
    AppointmentType.VISIT: "到访",
    AppointmentType.TRIAL: "试听/测评",
}

APPOINTMENT_STATUS_LABELS = {
    AppointmentStatus.SCHEDULED: "待进行",
    AppointmentStatus.RESCHEDULED: "已改期",
    AppointmentStatus.ARRIVED: "已到访",
    AppointmentStatus.COMPLETED: "已完成",
    AppointmentStatus.NO_SHOW: "未到访",
    AppointmentStatus.CANCELLED: "已取消",
}

TASK_TYPE_LABELS = {
    "first_touch": "首次触达",
    "overdue_followup": "超期跟进",
    "today_followup": "今日跟进",
    "schedule_trial": "安排试听",
    "plan_after_trial": "试听后方案",
    "close_quote": "成交推进",
    "weekly_maintenance": "成交维护",
    "pause_reactivation": "暂缓恢复",
    "lost_reactivation": "流失重启",
    "appointment_recovery": "邀约挽回",
    "manual_task": "主管任务",
}

PRIORITY_LABELS = {
    "high": "高",
    "medium": "中",
    "low": "低",
}

NEXT_ACTION_LABELS = {
    CustomerStage.NEW_LEAD: "完成首次联系",
    CustomerStage.FIRST_CONTACT: "继续确认需求",
    CustomerStage.CONTACTED_WAIT_INVITE: "推进正式邀约",
    CustomerStage.CONTACTED_WAIT_TRIAL: "安排试听/测评",
    CustomerStage.INVITED_WAIT_VISIT: "确认到访安排",
    CustomerStage.VISITED_WAIT_TRIAL: "安排试听/测评",
    CustomerStage.TRIAL_WAIT_PLAN: "准备方案沟通",
    CustomerStage.QUOTED_WAIT_CLOSE: "推进成交确认",
    CustomerStage.WON: "完成本周维护",
    CustomerStage.PAUSED: "按恢复日期跟进",
    CustomerStage.LOST: "当前机会已结束",
}


def _customer_code(customer_id: UUID) -> str:
    return f"KH-{customer_id.hex[:8].upper()}"


def _task_code(task_id: str) -> str:
    digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:8].upper()
    return f"RW-{digest}"


def _appointment_code(appointment_id: UUID) -> str:
    return f"YY-{appointment_id.hex[:8].upper()}"


def _epoch_milliseconds(value: datetime | None) -> int | None:
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return int(aware.timestamp() * 1000)


def _field(name: str, field_type: int, description: str) -> BitableFieldSpec:
    return BitableFieldSpec(
        field_name=name,
        type=field_type,
        description=description,
    )


def _customer_projection(
    customers: list[Customer],
    owners: dict[UUID, User],
    latest_followups: dict[UUID, CustomerFollowup],
    next_appointments: dict[UUID, CustomerAppointment],
) -> BitableProjectionTable:
    records = []
    for customer in customers:
        latest = latest_followups.get(customer.customer_id)
        appointment = next_appointments.get(customer.customer_id)
        records.append(
            {
                "客户代号": _customer_code(customer.customer_id),
                "当前阶段": STAGE_LABELS.get(customer.current_stage, customer.current_stage.value),
                "年级": customer.student_grade,
                "意向科目": customer.intent_subject,
                "负责人": owners.get(customer.owner_id).name if customer.owner_id in owners else "待分配",
                "下一步动作": NEXT_ACTION_LABELS[customer.current_stage],
                "下次跟进时间": _epoch_milliseconds(latest.next_followup_at if latest else None),
                "最近跟进时间": _epoch_milliseconds(latest.followup_time if latest else None),
                "下一正式邀约": _epoch_milliseconds(appointment.scheduled_at if appointment else None),
                "系统客户编号": str(customer.customer_id),
            }
        )
    return BitableProjectionTable(
        key="customer_progress",
        name="客户推进",
        primary_field="客户代号",
        fields=[
            _field("客户代号", 1, "脱敏客户代号，不包含家长或学生姓名。"),
            _field("当前阶段", 3, "由转化助手状态机计算，只读。"),
            _field("年级", 3, "用于主管筛选业务结构。"),
            _field("意向科目", 3, "用于主管筛选业务结构。"),
            _field("负责人", 3, "当前客户负责人。"),
            _field("下一步动作", 1, "按当前阶段生成的标准动作，不复制自由文本。"),
            _field("下次跟进时间", 5, "最近一次正式跟进约定时间。"),
            _field("最近跟进时间", 5, "最近一次跟进发生时间。"),
            _field("下一正式邀约", 5, "下一条待进行或已改期正式邀约。"),
            _field("系统客户编号", 1, "系统内部幂等编号，后续同步使用。"),
        ],
        records=records,
    )


def _appointment_projection(
    appointments: list[CustomerAppointment],
    customers: dict[UUID, Customer],
    owners: dict[UUID, User],
) -> BitableProjectionTable:
    records = []
    for appointment in appointments:
        customer = customers.get(appointment.customer_id)
        if customer is None:
            continue
        records.append(
            {
                "邀约代号": _appointment_code(appointment.appointment_id),
                "客户代号": _customer_code(customer.customer_id),
                "邀约类型": APPOINTMENT_TYPE_LABELS[appointment.appointment_type],
                "邀约状态": APPOINTMENT_STATUS_LABELS[appointment.status],
                "开始时间": _epoch_milliseconds(appointment.scheduled_at),
                "负责人": owners.get(appointment.consultant_id).name
                if appointment.consultant_id in owners
                else "待确认",
                "意向科目": customer.intent_subject,
                "校区": customer.campus_name or "待确认",
                "系统邀约编号": str(appointment.appointment_id),
            }
        )
    return BitableProjectionTable(
        key="formal_appointments",
        name="正式邀约",
        primary_field="邀约代号",
        fields=[
            _field("邀约代号", 1, "脱敏邀约代号。"),
            _field("客户代号", 1, "关联客户推进视图的稳定代号。"),
            _field("邀约类型", 3, "到访或试听/测评。"),
            _field("邀约状态", 3, "由系统正式邀约状态计算，只读。"),
            _field("开始时间", 5, "正式邀约当前生效时间。"),
            _field("负责人", 3, "当前邀约负责人。"),
            _field("意向科目", 3, "客户当前意向科目。"),
            _field("校区", 3, "邀约所属校区，不包含客户住址。"),
            _field("系统邀约编号", 1, "系统内部幂等编号，后续同步使用。"),
        ],
        records=records,
    )


def _task_projection(
    db: Session,
    current_user: User,
    customers: dict[UUID, Customer],
    owners: dict[UUID, User],
) -> BitableProjectionTable:
    records = []
    task_center = build_task_center(db, current_user)
    for task in task_center.items:
        customer = customers.get(task.customer_id) if task.customer_id else None
        owner_id = customer.owner_id if customer else task.assigned_to
        records.append(
            {
                "任务代号": _task_code(task.task_id),
                "客户代号": _customer_code(customer.customer_id) if customer else "无绑定客户",
                "任务类型": TASK_TYPE_LABELS.get(task.task_type, "业务待办"),
                "优先级": PRIORITY_LABELS.get(task.priority, task.priority),
                "截止时间": _epoch_milliseconds(task.due_at),
                "是否超期": task.is_overdue,
                "当前阶段": STAGE_LABELS.get(customer.current_stage, customer.current_stage.value)
                if customer
                else "无客户阶段",
                "负责人": owners.get(owner_id).name if owner_id in owners else "待确认",
                "处理入口": (
                    f"/followup-workbench?customerId={customer.customer_id}"
                    if customer
                    else "/task-center"
                ),
                "系统任务编号": task.task_id,
            }
        )
    return BitableProjectionTable(
        key="task_risks",
        name="待办风险",
        primary_field="任务代号",
        fields=[
            _field("任务代号", 1, "脱敏任务代号。"),
            _field("客户代号", 1, "关联客户推进视图的稳定代号。"),
            _field("任务类型", 3, "只展示业务类别，不复制任务描述或沟通内容。"),
            _field("优先级", 3, "由系统任务规则计算。"),
            _field("截止时间", 5, "任务当前截止时间。"),
            _field("是否超期", 7, "由系统按截止时间计算。"),
            _field("当前阶段", 3, "客户当前业务阶段。"),
            _field("负责人", 3, "客户负责人或主管任务执行人。"),
            _field("处理入口", 1, "返回转化助手完成正式业务操作的相对路径。"),
            _field("系统任务编号", 1, "系统内部幂等编号，后续同步使用。"),
        ],
        records=records,
    )


def build_bitable_projection(
    db: Session,
    current_user: User,
) -> BitableProjectionPreview:
    customers = list(
        db.scalars(
            select(Customer)
            .where(Customer.is_deleted.is_(False))
            .order_by(Customer.updated_at.desc())
            .limit(MAX_PROJECTION_RECORDS)
        ).all()
    )
    customers_by_id = {customer.customer_id: customer for customer in customers}
    customer_ids = list(customers_by_id)
    owner_ids = {
        customer.owner_id
        for customer in customers
        if customer.owner_id is not None
    }

    appointments = (
        list(
            db.scalars(
                select(CustomerAppointment)
                .where(CustomerAppointment.customer_id.in_(customer_ids))
                .order_by(CustomerAppointment.scheduled_at.desc())
                .limit(MAX_PROJECTION_RECORDS)
            ).all()
        )
        if customer_ids
        else []
    )
    owner_ids.update(appointment.consultant_id for appointment in appointments)
    owners = (
        {
            user.user_id: user
            for user in db.scalars(select(User).where(User.user_id.in_(owner_ids))).all()
        }
        if owner_ids
        else {}
    )

    latest_followups: dict[UUID, CustomerFollowup] = {}
    if customer_ids:
        for followup in db.scalars(
            select(CustomerFollowup)
            .where(CustomerFollowup.customer_id.in_(customer_ids))
            .order_by(
                CustomerFollowup.customer_id,
                CustomerFollowup.followup_time.desc(),
            )
        ).all():
            latest_followups.setdefault(followup.customer_id, followup)

    active_statuses = {
        AppointmentStatus.SCHEDULED,
        AppointmentStatus.RESCHEDULED,
    }
    next_appointments: dict[UUID, CustomerAppointment] = {}
    for appointment in sorted(appointments, key=lambda item: item.scheduled_at):
        if appointment.status in active_statuses:
            next_appointments.setdefault(appointment.customer_id, appointment)

    return BitableProjectionPreview(
        source_of_truth="system_database",
        writeback_enabled=False,
        visibility_scope="manager_only_masked",
        excluded_fields=EXCLUDED_FIELDS,
        tables=[
            _customer_projection(
                customers,
                owners,
                latest_followups,
                next_appointments,
            ),
            _appointment_projection(appointments, customers_by_id, owners),
            _task_projection(db, current_user, customers_by_id, owners),
        ],
    )


def build_synthetic_bitable_projection(
    template: BitableProjectionPreview,
) -> BitableProjectionPreview:
    sample_time = int(
        datetime(2026, 8, 1, 10, 0, tzinfo=CHINA_TZ).timestamp() * 1000
    )
    sample_records = {
        "customer_progress": [
            {
                "客户代号": "KH-DEMO001",
                "当前阶段": "待邀约",
                "年级": "初二",
                "意向科目": "数学",
                "负责人": "合成咨询师",
                "下一步动作": "推进正式邀约",
                "下次跟进时间": sample_time,
                "最近跟进时间": sample_time - 3_600_000,
                "下一正式邀约": sample_time + 86_400_000,
                "系统客户编号": "synthetic-customer-001",
            }
        ],
        "formal_appointments": [
            {
                "邀约代号": "YY-DEMO001",
                "客户代号": "KH-DEMO001",
                "邀约类型": "试听/测评",
                "邀约状态": "待进行",
                "开始时间": sample_time + 86_400_000,
                "负责人": "合成咨询师",
                "意向科目": "数学",
                "校区": "合成校区",
                "系统邀约编号": "synthetic-appointment-001",
            }
        ],
        "task_risks": [
            {
                "任务代号": "RW-DEMO001",
                "客户代号": "KH-DEMO001",
                "任务类型": "安排试听",
                "优先级": "高",
                "截止时间": sample_time,
                "是否超期": False,
                "当前阶段": "待邀约",
                "负责人": "合成咨询师",
                "处理入口": "/followup-workbench?customerId=synthetic-customer-001",
                "系统任务编号": "synthetic-task-001",
            }
        ],
    }
    return template.model_copy(
        update={
            "source_of_truth": "synthetic_acceptance",
            "tables": [
                table.model_copy(update={"records": sample_records[table.key]})
                for table in template.tables
            ],
        }
    )


def _require_bitable_live(confirm_live: bool) -> None:
    mode = settings.feishu_bitable_mode.strip().lower()
    if not confirm_live:
        raise ValueError("真实多维表格操作需要显式确认 confirm_live=true。")
    if mode != "live":
        raise ValueError("飞书多维表格真实同步尚未启用。")
    if not settings.feishu_app_id or not settings.feishu_app_secret:
        raise ValueError("飞书应用凭证尚未配置完整。")


def _binding_app_url(binding: FeishuBitableBinding) -> str:
    return FeishuBitableClient.app_url(
        binding.app_token,
        binding.customer_table_id,
    )


def bitable_config_status(db: Session) -> dict:
    mode = settings.feishu_bitable_mode.strip().lower()
    credentials_configured = bool(settings.feishu_app_id and settings.feishu_app_secret)
    binding = db.scalar(select(FeishuBitableBinding).limit(1))
    return {
        "mode": mode,
        "credentials_configured": credentials_configured,
        "live_ready": mode == "live" and credentials_configured,
        "bound": bool(
            binding
            and binding.status == FeishuBitableBindingStatus.READY
            and all(
                (
                    binding.customer_table_id,
                    binding.appointment_table_id,
                    binding.task_table_id,
                )
            )
        ),
        "binding": binding,
        "app_url": _binding_app_url(binding) if binding else None,
    }


def _table_id(binding: FeishuBitableBinding, table_key: str) -> str | None:
    return getattr(binding, BITABLE_TABLE_ID_FIELDS[table_key])


def _set_table_id(
    binding: FeishuBitableBinding,
    table_key: str,
    table_id: str,
) -> None:
    setattr(binding, BITABLE_TABLE_ID_FIELDS[table_key], table_id)


def _ensure_table_fields(
    client: FeishuBitableClient,
    app_token: str,
    table_id: str,
    table: BitableProjectionTable,
    *,
    clean_generated_test_fields: bool,
) -> None:
    fields = client.list_fields(app_token, table_id)
    primary = next((item for item in fields if item.get("is_primary")), None)
    if primary is None:
        raise FeishuBitableError(f"数据表“{table.name}”缺少主字段。")
    if primary.get("field_name") != table.primary_field or primary.get("type") != 1:
        client.update_primary_field(
            app_token,
            table_id,
            str(primary["field_id"]),
            table.primary_field,
        )

    desired_names = {field.field_name for field in table.fields}
    if clean_generated_test_fields:
        for field in fields:
            if (
                not field.get("is_primary")
                and field.get("field_name") in GENERATED_TEST_FIELDS
                and field.get("field_name") not in desired_names
            ):
                client.delete_field(app_token, table_id, str(field["field_id"]))

    existing_names = {
        item.get("field_name")
        for item in client.list_fields(app_token, table_id)
    }
    for field in table.fields:
        if field.field_name in existing_names:
            continue
        client.create_field(
            app_token,
            table_id,
            field_name=field.field_name,
            field_type=field.type,
            description=field.description,
        )


def setup_bitable_binding(
    db: Session,
    current_user: User,
    template: BitableProjectionPreview,
    *,
    confirm_live: bool,
    existing_app_token: str | None = None,
    share_with_current_user: bool = True,
    client: FeishuBitableClient | None = None,
) -> FeishuBitableBinding:
    _require_bitable_live(confirm_live)
    remote = client or FeishuBitableClient()
    binding = db.scalar(select(FeishuBitableBinding).limit(1))
    is_new_binding = binding is None
    try:
        if binding is not None and existing_app_token:
            if binding.app_token != existing_app_token:
                raise ValueError("当前工作空间已经绑定其他多维表格，禁止直接替换。")
        if binding is None:
            if existing_app_token:
                remote.get_app(existing_app_token)
                app_token = existing_app_token
            else:
                app_token, _ = remote.create_app("教培转化助手｜只读协作镜像")
            binding = FeishuBitableBinding(
                workspace_id=get_session_workspace(db),
                app_token=app_token,
            )
            db.add(binding)
            db.flush()

        tables = remote.list_tables(binding.app_token)
        tables_by_name = {
            str(item.get("name")): str(item.get("table_id"))
            for item in tables
            if item.get("name") and item.get("table_id")
        }
        claimed_ids = {
            table_id
            for key in BITABLE_TABLE_ID_FIELDS
            if (table_id := _table_id(binding, key))
        }
        for index, table in enumerate(template.tables):
            table_id = _table_id(binding, table.key)
            if not table_id:
                table_id = tables_by_name.get(table.name)
            if not table_id and index == 0:
                reusable = next(
                    (
                        str(item["table_id"])
                        for item in tables
                        if item.get("table_id") not in claimed_ids
                    ),
                    None,
                )
                table_id = reusable
            if table_id:
                remote.update_table_name(binding.app_token, table_id, table.name)
            else:
                table_id = remote.create_table(
                    binding.app_token,
                    table.name,
                    table.primary_field,
                )
            claimed_ids.add(table_id)
            _set_table_id(binding, table.key, table_id)
            _ensure_table_fields(
                remote,
                binding.app_token,
                table_id,
                table,
                clean_generated_test_fields=is_new_binding,
            )

        if (
            is_new_binding
            and share_with_current_user
            and current_user.feishu_open_id
        ):
            remote.add_view_collaborator(
                binding.app_token,
                current_user.feishu_open_id,
            )

        binding.status = FeishuBitableBindingStatus.READY
        binding.error_message = None
        add_audit_log(
            db,
            action="feishu.bitable_setup",
            entity_type="feishu_bitable_binding",
            entity_id=binding.binding_id,
            actor_id=current_user.user_id,
            summary="完成飞书多维表格只读镜像初始化。",
            details={"table_keys": list(BITABLE_TABLE_ID_FIELDS)},
        )
        db.commit()
        db.refresh(binding)
        return binding
    except Exception as exc:
        db.rollback()
        if binding is not None:
            binding.status = FeishuBitableBindingStatus.FAILED
            binding.error_message = str(exc)[:1000]
            db.add(binding)
            db.commit()
        raise


def _remote_key(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in value
        ).strip()
    if isinstance(value, dict):
        return str(value.get("text") or value.get("link") or "").strip()
    return str(value).strip()


def _record_fields(table: BitableProjectionTable, record: dict) -> dict:
    allowed = {field.field_name for field in table.fields}
    return {
        name: value
        for name, value in record.items()
        if name in allowed
    }


def _sync_projection_table(
    client: FeishuBitableClient,
    app_token: str,
    table_id: str,
    table: BitableProjectionTable,
) -> BitableTableSyncResult:
    existing = client.list_records(app_token, table_id)
    existing_by_key: dict[str, dict] = {}
    delete_ids: list[str] = []
    for item in existing:
        record_id = str(item.get("record_id") or "")
        key = _remote_key((item.get("fields") or {}).get(table.primary_field))
        if not record_id:
            continue
        if not key or key in existing_by_key:
            delete_ids.append(record_id)
            continue
        existing_by_key[key] = item

    desired_by_key: dict[str, dict] = {}
    for record in table.records:
        key = _remote_key(record.get(table.primary_field))
        if not key:
            raise ValueError(f"数据表“{table.name}”存在缺少主键的投影记录。")
        if key in desired_by_key:
            raise ValueError(f"数据表“{table.name}”存在重复投影主键：{key}")
        desired_by_key[key] = _record_fields(table, record)

    create_records = [
        fields
        for key, fields in desired_by_key.items()
        if key not in existing_by_key
    ]
    update_records = [
        {
            "record_id": str(existing_by_key[key]["record_id"]),
            "fields": fields,
        }
        for key, fields in desired_by_key.items()
        if key in existing_by_key
    ]
    delete_ids.extend(
        str(item["record_id"])
        for key, item in existing_by_key.items()
        if key not in desired_by_key
    )

    if delete_ids:
        client.batch_delete_records(app_token, table_id, delete_ids)
    if create_records:
        client.batch_create_records(app_token, table_id, create_records)
    if update_records:
        client.batch_update_records(app_token, table_id, update_records)
    return BitableTableSyncResult(
        key=table.key,
        name=table.name,
        table_id=table_id,
        created=len(create_records),
        updated=len(update_records),
        deleted=len(delete_ids),
        total=len(desired_by_key),
    )


def refresh_bitable_projection(
    db: Session,
    current_user: User,
    projection: BitableProjectionPreview,
    *,
    confirm_live: bool,
    client: FeishuBitableClient | None = None,
) -> tuple[FeishuBitableBinding, list[BitableTableSyncResult]]:
    _require_bitable_live(confirm_live)
    binding = db.scalar(select(FeishuBitableBinding).limit(1))
    if binding is None:
        raise ValueError("当前工作空间尚未初始化飞书多维表格。")
    remote = client or FeishuBitableClient()
    try:
        results = []
        for table in projection.tables:
            table_id = _table_id(binding, table.key)
            if not table_id:
                raise ValueError(f"数据表“{table.name}”尚未完成绑定。")
            results.append(
                _sync_projection_table(
                    remote,
                    binding.app_token,
                    table_id,
                    table,
                )
            )
        binding.status = FeishuBitableBindingStatus.READY
        binding.last_synced_at = datetime.now(timezone.utc)
        binding.error_message = None
        add_audit_log(
            db,
            action="feishu.bitable_refresh",
            entity_type="feishu_bitable_binding",
            entity_id=binding.binding_id,
            actor_id=current_user.user_id,
            summary="刷新飞书多维表格只读镜像。",
            details={
                "source_of_truth": projection.source_of_truth,
                "writeback_enabled": projection.writeback_enabled,
                "table_counts": {
                    item.key: item.total
                    for item in results
                },
            },
        )
        db.commit()
        db.refresh(binding)
        return binding, results
    except Exception as exc:
        db.rollback()
        binding.status = FeishuBitableBindingStatus.FAILED
        binding.error_message = str(exc)[:1000]
        db.add(binding)
        db.commit()
        raise
