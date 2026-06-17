"""Forms API — 6 endpoints under /api/forms."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response, status
from pydantic import ValidationError

from admins.models.content_schemas import FormCreate, FormType, FormUpdate
from admins.services.content_db_service import get_content_db_service
from admins.services.email_service import send_form_submission_emails

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/forms",
    tags=["forms"],
    responses={500: {"description": "Internal server error"}},
)


def _to_response(row: dict) -> dict:
    return {
        "id": row["id"],
        "fullName": row["full_name"],
        "emailId": row["email_id"],
        "phoneNumber": row.get("phone_number"),
        "function": row.get("function"),
        "location": row.get("location"),
        "region": row.get("region"),
        "filePath": row.get("file_path"),
        "areaOfInterest": row.get("area_of_interest"),
        "howCanWeHelpYou": row.get("how_can_we_help_you"),
        "isAgreement": row["is_agreement"],
        "formType": row["form_type"],
        "isActive": row["is_active"],
        "createdBy": row.get("created_by"),
        "createdOn": row["created_on"].isoformat() if row.get("created_on") else None,
        "updatedBy": row.get("updated_by"),
        "updatedOn": row["updated_on"].isoformat() if row.get("updated_on") else None,
    }


def _paginate(rows: list[dict], total: int, limit: int, offset: int) -> dict:
    current_page = (offset // limit) + 1 if limit > 0 else 1
    total_pages = (total + limit - 1) // limit if limit > 0 else 1
    return {
        "data": [_to_response(r) for r in rows],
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


@router.get("", response_model=dict, summary="List all form submissions")
def list_forms(
    active_only: bool = Query(False),
    form_type: Optional[FormType] = Query(None, alias="formType"),
    region: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        form_type_value = form_type.value if form_type else None
        total = svc.count_forms(active_only=active_only, form_type=form_type_value, region=region)
        rows = svc.list_forms(active_only=active_only, form_type=form_type_value, region=region, limit=limit, offset=offset)
        return _paginate(rows, total, limit, offset)
    except Exception as e:
        LOGGER.error(f"Error listing forms: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve forms")


@router.get("/type/{form_type}", response_model=dict, summary="Filter forms by FormType")
def list_forms_by_type(
    form_type: FormType,
    active_only: bool = Query(False),
    region: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        form_type_value = form_type.value
        total = svc.count_forms(active_only=active_only, form_type=form_type_value, region=region)
        rows = svc.list_forms(active_only=active_only, form_type=form_type_value, region=region, limit=limit, offset=offset)
        return _paginate(rows, total, limit, offset)
    except Exception as e:
        LOGGER.error(f"Error listing forms by type {form_type}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve forms")


@router.get("/{form_id}", summary="Get form by ID")
def get_form(form_id: int) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_form_by_id(form_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Form with id '{form_id}' not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving form id {form_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve form")


@router.post("", status_code=status.HTTP_201_CREATED, summary="Submit new form")
def create_form(payload: FormCreate, background_tasks: BackgroundTasks) -> dict:
    try:
        svc = get_content_db_service()
        data = payload.model_dump(by_alias=False)
        if isinstance(data.get("form_type"), FormType):
            data["form_type"] = data["form_type"].value
        row = svc.create_form(data)
        response = _to_response(row)
        background_tasks.add_task(send_form_submission_emails, row)
        return response
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    except Exception as e:
        LOGGER.error(f"Error creating form: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create form")


@router.put("/{form_id}", summary="Update form submission")
def update_form(form_id: int, payload: FormUpdate) -> dict:
    try:
        svc = get_content_db_service()
        if not svc.get_form_by_id(form_id):
            raise HTTPException(status_code=404, detail=f"Form with id '{form_id}' not found")
        data = payload.model_dump(by_alias=False, exclude_none=True)
        if isinstance(data.get("form_type"), FormType):
            data["form_type"] = data["form_type"].value
        row = svc.update_form(form_id, data)
        if not row:
            raise HTTPException(status_code=500, detail="Update failed")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error updating form id {form_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update form")


@router.delete("/{form_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete form submission")
def delete_form(form_id: int) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_form(form_id):
            raise HTTPException(status_code=404, detail=f"Form with id '{form_id}' not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting form id {form_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete form")
