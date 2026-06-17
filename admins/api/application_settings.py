from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError

from admins.api.auth import get_current_user
from admins.models.content_schemas import (
    ApplicationSettingsCreate,
    ApplicationSettingsResponse,
    ApplicationSettingsUpdate,
)
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/application-settings",
    tags=["application-settings"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"description": "Unauthorized"},
        500: {"description": "Internal server error"},
    },
)


@router.post("", response_model=ApplicationSettingsResponse, status_code=status.HTTP_201_CREATED)
def create_application_setting(
    payload: ApplicationSettingsCreate,
    current_user: dict = Depends(get_current_user),
) -> ApplicationSettingsResponse:
    try:
        svc = get_content_db_service()
        data = payload.model_dump(by_alias=False)
        data["created_by"] = current_user.get("userid")
        row = svc.create_application_setting(data)
        return ApplicationSettingsResponse(**row)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    except Exception as e:
        LOGGER.error(f"Error creating application setting: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create application setting")


@router.get("", response_model=dict)
def list_application_settings(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        rows, total = svc.list_application_settings(limit=limit, offset=offset)
        current_page = (offset // limit) + 1 if limit > 0 else 1
        total_pages = (total + limit - 1) // limit if limit > 0 else 1
        return {
            "data": [ApplicationSettingsResponse(**r).model_dump(by_alias=True) for r in rows],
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
        LOGGER.error(f"Error listing application settings: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve application settings")


@router.get("/{setting_id}", response_model=ApplicationSettingsResponse)
def get_application_setting(setting_id: int) -> ApplicationSettingsResponse:
    try:
        svc = get_content_db_service()
        row = svc.get_application_setting_by_id(setting_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Application setting with ID {setting_id} not found")
        return ApplicationSettingsResponse(**row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving application setting {setting_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve application setting")


@router.put("/{setting_id}", response_model=ApplicationSettingsResponse)
def update_application_setting(
    setting_id: int,
    payload: ApplicationSettingsUpdate,
    current_user: dict = Depends(get_current_user),
) -> ApplicationSettingsResponse:
    try:
        svc = get_content_db_service()
        if not svc.get_application_setting_by_id(setting_id):
            raise HTTPException(status_code=404, detail=f"Application setting with ID {setting_id} not found")
        data = payload.model_dump(by_alias=False, exclude_unset=True, exclude_none=True)
        data["updated_by"] = current_user.get("userid")
        row = svc.update_application_setting(setting_id, data)
        if not row:
            raise HTTPException(status_code=500, detail="Update failed")
        return ApplicationSettingsResponse(**row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error updating application setting {setting_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update application setting")


@router.delete("/{setting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application_setting(setting_id: int) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_application_setting(setting_id):
            raise HTTPException(status_code=404, detail=f"Application setting with ID {setting_id} not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting application setting {setting_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete application setting")
