"""Pages API — 7 endpoints under /api/pages.

Route order: /admin/all, /id/{page_id} registered before /{page_name} to avoid
wildcard capture.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import ValidationError

from admins.models.content_schemas import PageCreate, PageUpdate
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/pages",
    tags=["pages"],
    responses={500: {"description": "Internal server error"}},
)


def _to_response(row: dict) -> dict:
    return {
        "id": row["id"],
        "page": row["page"],
        "version": row["version"],
        "tags": row.get("tags"),
        "meta": row["meta"],
        "sections": row.get("sections", []),
        "sectionGapPx": row.get("section_gap_px", "40"),
        "isPublished": row["is_published"],
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@router.get("", response_model=dict, summary="List all pages")
def list_pages(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        total = svc.count_pages(published_only=False)
        rows = svc.list_pages(published_only=False, limit=limit, offset=offset)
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
        LOGGER.error(f"Error listing pages: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve pages")


# /id/{page_id} must be registered before /{page_name}
@router.get("/id/{page_id}", summary="Get page by numeric ID")
def get_page_by_id(page_id: int) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_page_by_id(page_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Page with id '{page_id}' not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving page id {page_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve page")


@router.get("/{page_name}", summary="Get page by page identifier")
def get_page(page_name: str) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_page_by_page(page_name)
        if not row:
            raise HTTPException(status_code=404, detail=f"Page with page '{page_name}' not found")
        if not row["is_published"]:
            raise HTTPException(status_code=404, detail="Page not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving page {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve page")


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create new page")
def create_page(payload: PageCreate) -> dict:
    try:
        svc = get_content_db_service()
        data = payload.model_dump(by_alias=False)
        row = svc.create_page(data)
        return _to_response(row)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    except Exception as e:
        if "duplicate key" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=409, detail=f"Page with page '{payload.page}' already exists")
        LOGGER.error(f"Error creating page: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create page")


@router.put("/{page_name}", summary="Update page by page identifier")
def update_page(page_name: str, payload: PageUpdate) -> dict:
    try:
        svc = get_content_db_service()
        if not svc.get_page_by_page(page_name):
            raise HTTPException(status_code=404, detail=f"Page with page '{page_name}' not found")
        data = payload.model_dump(by_alias=False, exclude_none=True)
        row = svc.update_page(page_name, data)
        if not row:
            raise HTTPException(status_code=500, detail="Update failed")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error updating page {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update page")


@router.delete("/{page_name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete page")
def delete_page(page_name: str) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_page(page_name):
            raise HTTPException(status_code=404, detail=f"Page with page '{page_name}' not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting page {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete page")
