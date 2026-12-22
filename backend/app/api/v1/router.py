"""The v1 API surface."""

from fastapi import APIRouter

from app.api.v1.routes import auth, chat, goals, graph, health, memories, mood, settings

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(chat.router)
api_router.include_router(memories.router)
api_router.include_router(goals.router)
api_router.include_router(mood.router)
api_router.include_router(graph.router)
api_router.include_router(settings.router)
