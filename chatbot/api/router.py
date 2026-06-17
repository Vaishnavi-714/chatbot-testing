"""Aggregate FastAPI router — registers all endpoint routers."""

from fastapi import APIRouter

from chatbot.api.endpoints import admin, chat, health

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(chat.router)
router.include_router(admin.router)
