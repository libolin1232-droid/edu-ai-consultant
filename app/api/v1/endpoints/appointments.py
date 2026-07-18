from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.appointment import AppointmentStatus, CustomerAppointment
from app.models.customer import Customer
from app.models.followup import CustomerFollowup
from app.models.user import User, UserRole
from app.schemas.appointment import (
    AppointmentChangeResponse,
    AppointmentCreate,
    AppointmentResponse,
    AppointmentUpdate,
)
from app.services.appointment_service import (
    create_appointment,
    list_appointment_changes,
    list_appointments,
    update_appointment,
)

router = APIRouter()


def _accessible_customer(customer_id: UUID, db: Session, current_user: User) -> Customer:
    customer = db.get(Customer, customer_id)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found.")
    if current_user.role == UserRole.CONSULTANT and customer.owner_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer access denied.")
    return customer


def _accessible_appointment(appointment_id: UUID, db: Session, current_user: User) -> CustomerAppointment:
    appointment = db.get(CustomerAppointment, appointment_id)
    if not appointment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    if current_user.role == UserRole.CONSULTANT:
        customer = db.get(Customer, appointment.customer_id)
        if (
            not customer
            or customer.owner_id != current_user.user_id
            or appointment.consultant_id != current_user.user_id
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Appointment access denied.")
    return appointment


@router.get("", response_model=list[AppointmentResponse])
def list_appointment_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    customer_id: UUID | None = Query(default=None),
    status_filter: AppointmentStatus | None = Query(default=None, alias="status"),
) -> list[AppointmentResponse]:
    if customer_id:
        _accessible_customer(customer_id, db, current_user)
    owner_id = current_user.user_id if current_user.role == UserRole.CONSULTANT else None
    appointments = list_appointments(
        db=db,
        owner_id=owner_id,
        customer_id=customer_id,
        status=status_filter,
    )
    return [AppointmentResponse.model_validate(item) for item in appointments]


@router.post("", response_model=AppointmentResponse, status_code=status.HTTP_201_CREATED)
def create_appointment_endpoint(
    payload: AppointmentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AppointmentResponse:
    _accessible_customer(payload.customer_id, db, current_user)
    if payload.source_followup_id:
        followup = db.get(CustomerFollowup, payload.source_followup_id)
        if not followup or followup.customer_id != payload.customer_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source followup not found.")
    appointment = create_appointment(db=db, payload=payload, consultant_id=current_user.user_id)
    return AppointmentResponse.model_validate(appointment)


@router.patch("/{appointment_id}", response_model=AppointmentResponse)
def update_appointment_endpoint(
    appointment_id: UUID,
    payload: AppointmentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AppointmentResponse:
    appointment = _accessible_appointment(appointment_id, db, current_user)
    customer = _accessible_customer(appointment.customer_id, db, current_user)
    updated = update_appointment(
        db=db,
        appointment=appointment,
        customer=customer,
        payload=payload,
        changed_by=current_user.user_id,
    )
    return AppointmentResponse.model_validate(updated)


@router.get("/{appointment_id}/history", response_model=list[AppointmentChangeResponse])
def list_appointment_history_endpoint(
    appointment_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AppointmentChangeResponse]:
    appointment = _accessible_appointment(appointment_id, db, current_user)
    changes = list_appointment_changes(db, appointment.appointment_id)
    return [AppointmentChangeResponse.model_validate(item) for item in changes]
