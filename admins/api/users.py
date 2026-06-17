"""User management API — 6 JWT-protected endpoints under /api/users.

Route order: /count registered before /{userid} to avoid wildcard capture.
"""

from __future__ import annotations

import hashlib
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from admins.api.auth import get_current_user
from admins.models.content_schemas import UserCreate, UserResponse, UserUpdate
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/users",
    tags=["users"],
    dependencies=[Depends(get_current_user)],
    responses={401: {"description": "Unauthorized - missing or invalid token"}},
)


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


@router.post("", response_model=UserResponse, status_code=201)
def create_user(user_data: UserCreate) -> UserResponse:
    try:
        svc = get_content_db_service()
        if svc.get_user_by_email(user_data.emailid):
            raise HTTPException(status_code=400, detail=f"User with email '{user_data.emailid}' already exists")
        db_data = user_data.model_dump(exclude={"password"})
        db_data["password_hash"] = hash_password(user_data.password)
        created = svc.create_user(db_data)
        return UserResponse(**created)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Failed to create user: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create user")


@router.get("", response_model=dict)
def list_users(
    active_only: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        total = svc.count_users(active_only=active_only)
        users = svc.list_users(active_only=active_only, limit=limit, offset=offset)
        current_page = (offset // limit) + 1 if limit > 0 else 1
        total_pages = (total + limit - 1) // limit if limit > 0 else 1
        return {
            "data": [UserResponse(**u).model_dump(by_alias=True) for u in users],
            "pagination": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "currentPage": current_page,
                "totalPages": total_pages,
                "hasNext": offset + limit < total,
                "hasPrevious": offset > 0,
            },
        }
    except Exception as e:
        LOGGER.error(f"Failed to list users: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve users")


# /count must come before /{userid}
@router.get("/count", response_model=dict)
def count_users(
    active_only: bool = Query(True),
) -> dict:
    try:
        svc = get_content_db_service()
        return {"count": svc.count_users(active_only=active_only)}
    except Exception as e:
        LOGGER.error(f"Failed to count users: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to count users")


@router.get("/{userid}", response_model=UserResponse)
def get_user(userid: int) -> UserResponse:
    try:
        svc = get_content_db_service()
        user = svc.get_user_by_id(userid)
        if not user:
            raise HTTPException(status_code=404, detail=f"User with ID {userid} not found")
        return UserResponse(**user)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Failed to get user {userid}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve user")


@router.put("/{userid}", response_model=UserResponse)
def update_user(userid: int, user_data: UserUpdate) -> UserResponse:
    try:
        svc = get_content_db_service()
        existing = svc.get_user_by_id(userid)
        if not existing:
            raise HTTPException(status_code=404, detail=f"User with ID {userid} not found")
        update_data = user_data.model_dump(exclude_unset=True, exclude_none=True)
        if "emailid" in update_data and update_data["emailid"] != existing["emailid"]:
            email_user = svc.get_user_by_email(update_data["emailid"])
            if email_user and email_user["userid"] != userid:
                raise HTTPException(status_code=400, detail=f"Email '{update_data['emailid']}' is already in use")
        if "password" in update_data:
            update_data["password_hash"] = hash_password(update_data.pop("password"))
        updated = svc.update_user(userid, update_data)
        if not updated:
            raise HTTPException(status_code=404, detail=f"User with ID {userid} not found")
        return UserResponse(**updated)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Failed to update user {userid}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update user")


@router.delete("/{userid}", status_code=204)
def delete_user(userid: int) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_user(userid):
            raise HTTPException(status_code=404, detail=f"User with ID {userid} not found")
        return Response(status_code=204)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Failed to delete user {userid}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete user")
