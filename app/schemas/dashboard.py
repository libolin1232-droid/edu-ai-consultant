from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.schemas.data_quality import DataQualitySummary
from app.schemas.knowledge import KnowledgeEffectivenessSummary


class CountItem(BaseModel):
    key: str
    label: str
    count: int


class WeeklyAppointmentSummary(BaseModel):
    week_start: str
    week_end: str
    total: int
    visit_total: int
    trial_total: int
    scheduled: int
    arrived: int
    completed: int
    no_show: int
    cancelled: int
    rescheduled: int
    result_count: int
    success_count: int
    success_rate: float


class AppointmentRecoveryItem(BaseModel):
    appointment_id: UUID
    task_id: str
    customer_id: UUID
    consultant_id: UUID
    consultant_name: str
    parent_name: str
    student_grade: str
    intent_subject: str
    appointment_status: str
    scheduled_at: datetime
    tracking_status: str
    notes: str | None = None
    resume_at: datetime | None = None
    updated_at: datetime | None = None


class AppointmentRecoveryTrackingResponse(BaseModel):
    total: int
    pending: int
    deferred: int
    resolved: int
    items: list[AppointmentRecoveryItem]


class ConversionTrendPoint(BaseModel):
    week_start: str
    week_label: str
    new_customers: int
    invited: int
    visited: int
    trial: int
    won: int


class StageConversionRateItem(BaseModel):
    key: str
    label: str
    reached: int
    previous_reached: int
    from_previous_rate: float
    from_lead_rate: float


class ConversionHistoryResponse(BaseModel):
    period_days: int
    cohort_start: str
    cohort_end: str
    cohort_size: int
    stage_log_customer_count: int
    stage_log_coverage_rate: float
    sample_sufficient: bool
    trend: list[ConversionTrendPoint]
    stage_rates: list[StageConversionRateItem]


class ConsultantCapabilityIssue(BaseModel):
    issue_id: str
    consultant_id: UUID
    consultant_name: str
    category: str
    category_label: str
    severity: str
    issue_count: int
    title: str
    detail: str
    suggested_action: str
    sample_customer_id: UUID | None = None
    sample_customer_name: str | None = None
    task_title: str
    task_description: str


class CapabilityIssueTrackingResponse(BaseModel):
    total: int
    high_count: int
    affected_consultant_count: int
    items: list[ConsultantCapabilityIssue]


class PeriodReviewResponse(BaseModel):
    period_key: str
    period_label: str
    start_at: str
    end_at: str
    total_followups: int
    valid_followups: int
    valid_contact_rate: float
    visit_intent_count: int
    trial_intent_count: int
    overdue_followup_count: int
    lost_count: int
    trust_risk_count: int
    top_objection: CountItem | None
    loss_reason_distribution: list[CountItem]
    action_suggestions: list[str]


class DashboardOverviewResponse(BaseModel):
    total_customers: int
    active_customers: int
    won_customers: int
    lost_customers: int
    total_followups: int
    valid_followups: int
    valid_contact_rate: float
    visit_intent_count: int
    trial_intent_count: int
    trust_risk_count: int
    knowledge_gap_count: int
    school_gap_count: int
    stage_distribution: list[CountItem]
    objection_distribution: list[CountItem]
    loss_reason_distribution: list[CountItem]
    action_suggestions: list[str]
    weekly_review: PeriodReviewResponse
    monthly_review: PeriodReviewResponse
    knowledge_effectiveness: KnowledgeEffectivenessSummary
    data_quality: DataQualitySummary
    weekly_appointments: WeeklyAppointmentSummary
    conversion_funnel: list[CountItem]


class ConsultantPerformanceItem(BaseModel):
    consultant_id: str
    consultant_name: str
    total_customers: int
    active_customers: int
    won_customers: int
    lost_customers: int
    total_followups: int
    valid_followups: int
    valid_contact_rate: float
    total_tasks: int
    high_tasks: int
    overdue_tasks: int
    appointment_total: int
    appointment_recovery_count: int
    appointment_success_count: int
    data_quality_issue_count: int
    missing_outcome_count: int
    risk_level: str
    suggestion: str


class ManagerDashboardResponse(BaseModel):
    total_consultants: int
    total_sales_members: int
    total_customers: int
    active_customers: int
    won_customers: int
    lost_customers: int
    total_followups: int
    valid_followups: int
    valid_contact_rate: float
    total_tasks: int
    high_tasks: int
    overdue_tasks: int
    appointment_total: int
    appointment_result_count: int
    appointment_success_count: int
    appointment_success_rate: float
    appointment_recovery_count: int
    total_deal_amount: float
    items: list[ConsultantPerformanceItem]
    knowledge_effectiveness: KnowledgeEffectivenessSummary
    data_quality: DataQualitySummary
    weekly_appointments: WeeklyAppointmentSummary
    conversion_funnel: list[CountItem]
