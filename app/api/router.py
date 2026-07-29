from fastapi import APIRouter

from app.api.v1.endpoints import (
    ai_suggestions,
    appointments,
    auth,
    bitable_sync,
    calendar_sync,
    customer_imports,
    customers,
    dashboard,
    followups,
    knowledge,
    notifications,
    system,
    tasks,
    users,
    workspaces,
)

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(workspaces.router, prefix="/workspaces", tags=["workspaces"])
api_router.include_router(customer_imports.router, prefix="/customers", tags=["customer-import"])
api_router.include_router(customers.router, prefix="/customers", tags=["customers"])
api_router.include_router(followups.router, prefix="/followups", tags=["followups"])
api_router.include_router(appointments.router, prefix="/appointments", tags=["appointments"])
api_router.include_router(
    bitable_sync.router,
    prefix="/bitable-sync",
    tags=["bitable-sync"],
)
api_router.include_router(
    calendar_sync.router,
    prefix="/calendar-sync",
    tags=["calendar-sync"],
)
api_router.include_router(ai_suggestions.router, prefix="/ai", tags=["ai"])
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["knowledge"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])
api_router.include_router(tasks.router, prefix="/tasks", tags=["tasks"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
api_router.include_router(system.router, prefix="/system", tags=["system"])
