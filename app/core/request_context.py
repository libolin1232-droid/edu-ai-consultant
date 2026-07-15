import logging
import re
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.services.system_service import record_system_error_safely

logger = logging.getLogger(__name__)
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def install_request_context_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        supplied_request_id = request.headers.get("X-Request-ID", "")
        request_id = supplied_request_id if REQUEST_ID_PATTERN.fullmatch(supplied_request_id) else uuid4().hex
        request.state.request_id = request_id
        request.state.actor_id = None
        try:
            response = await call_next(request)
        except Exception as exc:
            actor_id = request.state.actor_id if isinstance(request.state.actor_id, UUID) else None
            error_id = record_system_error_safely(
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                actor_id=actor_id,
                error_type=type(exc).__name__,
            )
            logger.error(
                "Unhandled request error %s (request %s, type %s)",
                error_id,
                request_id,
                type(exc).__name__,
            )
            response = JSONResponse(
                status_code=500,
                content={"detail": "系统暂时无法完成请求，请向管理员提供错误编号。", "error_id": str(error_id)},
            )
        response.headers["X-Request-ID"] = request_id
        return response
