from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.router import api_router
from app.core.config import settings
from app.core.request_context import install_request_context_middleware
from app.services.health_service import inspect_runtime_readiness
from app.services.system_service import validate_runtime_config

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"


def create_application() -> FastAPI:
    validate_runtime_config(settings)
    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        version="0.1.0",
    )
    install_request_context_middleware(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/health", tags=["health"])
    def health_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/live", tags=["health"])
    def liveness_check() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", tags=["health"])
    def readiness_check(db: Session = Depends(get_db)):
        readiness = inspect_runtime_readiness(db)
        payload = {
            "status": "ready" if readiness.ready else "not_ready",
            "database": readiness.database_status,
            "schema": readiness.schema_status,
            "expected_tables": readiness.expected_table_count,
            "available_tables": readiness.available_table_count,
        }
        if not readiness.ready:
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.get("/demo", include_in_schema=False)
    def demo_page() -> FileResponse:
        return FileResponse(WEB_DIR / "dashboard.html")

    @app.get("/followup-workbench", include_in_schema=False)
    def followup_workbench_page() -> FileResponse:
        return FileResponse(WEB_DIR / "followup_workbench.html")

    @app.get("/customer-pool", include_in_schema=False)
    def customer_pool_page() -> FileResponse:
        return FileResponse(WEB_DIR / "customer_pool.html")

    @app.get("/customer-detail", include_in_schema=False)
    def customer_detail_page() -> FileResponse:
        return FileResponse(WEB_DIR / "customer_detail.html")

    @app.get("/followup-calendar", include_in_schema=False)
    def followup_calendar_page() -> FileResponse:
        return FileResponse(WEB_DIR / "followup_calendar.html")

    @app.get("/task-center", include_in_schema=False)
    def task_center_page() -> FileResponse:
        return FileResponse(WEB_DIR / "task_center.html")

    @app.get("/manager-dashboard", include_in_schema=False)
    def manager_dashboard_page() -> FileResponse:
        return FileResponse(WEB_DIR / "manager_dashboard.html")

    @app.get("/knowledge-admin", include_in_schema=False)
    def knowledge_admin_page() -> FileResponse:
        return FileResponse(WEB_DIR / "knowledge_admin.html")

    @app.get("/notification-center", include_in_schema=False)
    def notification_center_page() -> FileResponse:
        return FileResponse(WEB_DIR / "notification_center.html")

    @app.get("/user-admin", include_in_schema=False)
    def user_admin_page() -> FileResponse:
        return FileResponse(WEB_DIR / "user_admin.html")

    @app.get("/offboarding-handoffs", include_in_schema=False)
    def offboarding_handoffs_page() -> FileResponse:
        return FileResponse(WEB_DIR / "offboarding_handoffs.html")

    @app.get("/accept-invitation", include_in_schema=False)
    def accept_invitation_page() -> FileResponse:
        return FileResponse(WEB_DIR / "accept_invitation.html")

    @app.get("/system-admin", include_in_schema=False)
    def system_admin_page() -> FileResponse:
        return FileResponse(WEB_DIR / "system_admin.html")

    return app


app = create_application()
