from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import settings

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"


def create_application() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        debug=settings.app_debug,
        version="0.1.0",
    )
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/health", tags=["health"])
    def health_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/demo", include_in_schema=False)
    def demo_page() -> FileResponse:
        return FileResponse(WEB_DIR / "dashboard.html")

    @app.get("/followup-workbench", include_in_schema=False)
    def followup_workbench_page() -> FileResponse:
        return FileResponse(WEB_DIR / "followup_workbench.html")

    @app.get("/customer-pool", include_in_schema=False)
    def customer_pool_page() -> FileResponse:
        return FileResponse(WEB_DIR / "customer_pool.html")

    @app.get("/followup-calendar", include_in_schema=False)
    def followup_calendar_page() -> FileResponse:
        return FileResponse(WEB_DIR / "followup_calendar.html")

    return app


app = create_application()
