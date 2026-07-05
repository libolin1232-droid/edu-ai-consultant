from fastapi import APIRouter

from app.api.v1.endpoints import ai_suggestions, auth, customers, followups, users

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(customers.router, prefix="/customers", tags=["customers"])
api_router.include_router(followups.router, prefix="/followups", tags=["followups"])
api_router.include_router(ai_suggestions.router, prefix="/ai", tags=["ai"])
