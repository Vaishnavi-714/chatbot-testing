from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import ValidationError

from admins.models.content_schemas import AcceleratorCreate, AcceleratorUpdate
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/accelerators",
    tags=["accelerators"],
    responses={500: {"description": "Internal server error"}},
)


def _to_response(row: dict) -> dict:
    return {
        "id": row["id"],
        "page": row["page"],
        "slug": row.get("slug"),
        "version": row["version"],
        "tags": row.get("tags"),
        "industry": row.get("industry"),
        "service": row.get("service"),
        "meta": row["meta"],
        "sections": row["sections"],
        "isPublished": row["is_published"],
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@router.get("", response_model=dict)
def list_accelerators(
    industry: Optional[str] = Query(None, max_length=100),
    service: Optional[str] = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        rows, total = svc.list_accelerators(
            published_only=True, industry=industry, service=service, limit=limit, offset=offset
        )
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
    except Exception as e:
        LOGGER.error(f"Error listing accelerators: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve accelerators")


@router.get("/admin/all", response_model=dict)
def list_all_accelerators(
    industry: Optional[str] = Query(None, max_length=100),
    service: Optional[str] = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        rows, total = svc.list_accelerators(
            published_only=False, industry=industry, service=service, limit=limit, offset=offset
        )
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
    except Exception as e:
        LOGGER.error(f"Error listing all accelerators: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve accelerators")


@router.get("/{slug}")
def get_accelerator_by_slug(slug: str) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_accelerator_by_slug(slug)
        if not row:
            row = svc.get_accelerator_by_page(slug)
        if not row:
            raise HTTPException(status_code=404, detail=f"Accelerator '{slug}' not found")
        if not row["is_published"]:
            raise HTTPException(status_code=404, detail="Accelerator not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving accelerator {slug}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve accelerator")


@router.get("/page/{page_name}")
def get_accelerator_by_page(page_name: str) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_accelerator_by_page(page_name)
        if not row:
            raise HTTPException(status_code=404, detail=f"Accelerator with page '{page_name}' not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving accelerator by page {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve accelerator")


@router.post("", status_code=status.HTTP_201_CREATED)
def create_accelerator(payload: AcceleratorCreate) -> dict:
    try:
        svc = get_content_db_service()
        data = payload.model_dump(by_alias=False)
        if hasattr(data.get("meta"), "model_dump"):
            data["meta"] = data["meta"].model_dump(by_alias=False)
        row = svc.create_accelerator(data)
        return _to_response(row)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    except Exception as e:
        if "duplicate key" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=409, detail=f"Accelerator with page '{payload.page}' already exists")
        LOGGER.error(f"Error creating accelerator: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create accelerator")


@router.put("/{page_name}")
def update_accelerator(page_name: str, payload: AcceleratorUpdate) -> dict:
    try:
        svc = get_content_db_service()
        if not svc.get_accelerator_by_page(page_name):
            raise HTTPException(status_code=404, detail=f"Accelerator with page '{page_name}' not found")
        data = payload.model_dump(by_alias=False, exclude_none=True)
        if "meta" in data and hasattr(data["meta"], "model_dump"):
            data["meta"] = data["meta"].model_dump(by_alias=False)
        row = svc.update_accelerator(page_name, data)
        if not row:
            raise HTTPException(status_code=500, detail="Update failed")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error updating accelerator {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update accelerator")


@router.delete("/{page_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_accelerator(page_name: str) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_accelerator(page_name):
            raise HTTPException(status_code=404, detail=f"Accelerator with page '{page_name}' not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting accelerator {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete accelerator")
