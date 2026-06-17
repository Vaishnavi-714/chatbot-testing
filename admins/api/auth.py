"""Authentication API endpoints."""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from admins.models.content_schemas import LoginRequest, LoginResponse, LogoutResponse, UserResponse
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["authentication"])

security = HTTPBearer()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET_KEY", "")
    if not secret or secret == "change-me-in-production":
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured or uses the insecure default. "
            "Set a strong random secret in Azure App Settings."
        )
    return secret


def _jwt_algorithm() -> str:
    return os.environ.get("JWT_ALGORITHM", "HS256")


def _jwt_expire_minutes() -> int:
    return int(os.environ.get("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=_jwt_expire_minutes()))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, _jwt_secret(), algorithm=_jwt_algorithm())


def verify_token(token: str) -> dict:
    try:
        payload: dict = jwt.decode(token, _jwt_secret(), algorithms=[_jwt_algorithm()])
        return payload
    except JWTError as e:
        LOGGER.error(f"Token verification failed: {e}")
        raise HTTPException(
            status_code=401,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict:
    token = credentials.credentials
    payload = verify_token(token)
    emailid: Optional[str] = payload.get("sub")
    if emailid is None:
        raise HTTPException(
            status_code=401,
            detail="Could not validate credentials - missing email",
            headers={"WWW-Authenticate": "Bearer"},
        )
    svc = get_content_db_service()
    user = svc.get_user_by_email(emailid)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail=f"User not found for email: {emailid}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.post("/login", response_model=LoginResponse, status_code=200)
def login(credentials: LoginRequest) -> LoginResponse:
    """Authenticate user and return JWT access token."""
    try:
        svc = get_content_db_service()
        user = svc.get_user_by_email(credentials.emailid)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if hash_password(credentials.password) != user.get("password_hash"):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if not user.get("isactive", True):
            raise HTTPException(status_code=403, detail="User account is inactive")
        access_token = create_access_token(
            data={"sub": user["emailid"], "userid": user["userid"], "role": user.get("role", "user")}
        )
        return LoginResponse(
            accessToken=access_token,
            tokenType="bearer",
            user=UserResponse(**user),
        )
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Login error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Login failed")


@router.post("/logout", response_model=LogoutResponse, status_code=200)
async def logout(current_user: dict = Depends(get_current_user)) -> LogoutResponse:
    """Acknowledge logout (JWT is stateless; client discards token)."""
    try:
        LOGGER.info(f"User logged out: {current_user.get('emailid')}")
        return LogoutResponse(message="Logged out successfully")
    except Exception as e:
        LOGGER.error(f"Logout error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Logout failed")
