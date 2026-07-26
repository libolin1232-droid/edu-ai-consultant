from fastapi import HTTPException, status

from app.services.workspace_invitation_service import WorkspaceInvitationError


def workspace_invitation_http_error(
    exc: WorkspaceInvitationError,
) -> HTTPException:
    if exc.code == "not_found":
        code = status.HTTP_404_NOT_FOUND
    elif exc.code == "expired":
        code = status.HTTP_410_GONE
    elif exc.code in {
        "already_member",
        "pending_exists",
        "not_pending",
    }:
        code = status.HTTP_409_CONFLICT
    elif exc.code in {"forbidden_role", "forbidden_supervisor"}:
        code = status.HTTP_403_FORBIDDEN
    elif exc.code == "invalid_credentials":
        code = status.HTTP_401_UNAUTHORIZED
    else:
        code = status.HTTP_422_UNPROCESSABLE_ENTITY
    return HTTPException(status_code=code, detail=str(exc))
