from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class MemberHandoffSummaryResponse(BaseModel):
    handoff_id: UUID
    workspace_id: UUID
    departed_user_id: UUID
    departed_user_name: str
    receiving_manager_id: UUID
    receiving_manager_name: str
    triggered_by: UUID
    triggered_by_name: str
    status: str
    reason: str
    customer_count: int
    pending_task_count: int
    active_appointment_count: int
    created_at: datetime


class MemberHandoffCustomerResponse(BaseModel):
    handoff_item_id: UUID
    customer_id: UUID
    customer_name: str
    stage_at_handoff: str
    current_stage: str
    from_owner_id: UUID
    from_owner_name: str
    receiving_manager_id: UUID
    receiving_manager_name: str
    current_owner_id: UUID
    current_owner_name: str
    current_pool_manager_id: UUID | None = None
    pending_tasks_moved: int
    active_appointments_moved: int
    transferred_at: datetime


class MemberHandoffDetailResponse(MemberHandoffSummaryResponse):
    items: list[MemberHandoffCustomerResponse]
