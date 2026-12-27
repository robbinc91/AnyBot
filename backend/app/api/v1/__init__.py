"""API v1 router aggregating all versioned endpoints."""

from fastapi import APIRouter

from app.api.v1 import (
    admin,
    approvals,
    auth,
    bots,
    conversations,
    files,
    health,
    mcp,
    memories,
    providers,
    rooms,
    routines,
    users,
    workflows,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(admin.router)
api_router.include_router(providers.router)
api_router.include_router(bots.router)
api_router.include_router(conversations.router)
api_router.include_router(rooms.router)
api_router.include_router(files.router)
api_router.include_router(memories.router)
api_router.include_router(approvals.router)
api_router.include_router(routines.router)
api_router.include_router(mcp.router)
api_router.include_router(workflows.router)
