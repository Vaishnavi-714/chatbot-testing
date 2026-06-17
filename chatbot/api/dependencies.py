"""FastAPI shared dependency injectors."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from chatbot.config import ChatbotConfig, load_config
from chatbot.memory.memory_manager import MemoryManager

security = HTTPBearer(auto_error=False)


@lru_cache(maxsize=1)
def get_config() -> ChatbotConfig:
    return load_config()


def get_memory_manager(request: Request) -> MemoryManager:
    return request.app.state.memory_manager


def get_collection(request: Request):
    return request.app.state.collection


def get_embedder(request: Request):
    return request.app.state.embedder


def get_reranker(request: Request):
    # Reranker is preloaded eagerly during application startup (main.py lifespan).
    # Returns None if disabled or if preload failed — callers handle None gracefully.
    return request.app.state.reranker


def verify_admin_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    config: ChatbotConfig = Depends(get_config),
) -> str:
    expected = os.getenv(config.api.admin_token_env, "")
    if not expected:
        raise HTTPException(status_code=503, detail="Admin token not configured")
    if not credentials or credentials.credentials != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")
    return credentials.credentials
