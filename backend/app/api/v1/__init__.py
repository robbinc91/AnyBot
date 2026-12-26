"""API v1 router aggregating all versioned endpoints."""

from fastapi import APIRouter

from app.api.v1 import admin, auth, bots, conversations, files, health, providers, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(admin.router)
api_router.include_router(providers.router)
api_router.include_router(bots.router)
api_router.include_router(conversations.router)
api_router.include_router(files.router)
