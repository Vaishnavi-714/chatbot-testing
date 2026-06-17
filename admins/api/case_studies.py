"""Case Studies API — 8 endpoints under /api/case-studies."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import ValidationError

from admins.models.content_schemas import CaseStudyCreate, CaseStudyUpdate
from admins.services.content_db_service import get_content_db_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/case-studies",
    tags=["case-studies"],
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
        "tagLine": row.get("tag_line"),
        "meta": row["meta"],
        "sections": row["sections"],
        "isPublished": row["is_published"],
        "createdAt": row["created_at"].isoformat() if row.get("created_at") else None,
        "updatedAt": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@router.get("", response_model=dict, summary="List published case studies")
def list_case_studies(
    industry: Optional[str] = Query(None, max_length=100),
    service: Optional[str] = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        rows, total = svc.list_case_studies(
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
        LOGGER.error(f"Error listing case studies: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve case studies")


@router.get("/admin/all", response_model=dict, summary="List all case studies (admin)")
def list_all_case_studies(
    industry: Optional[str] = Query(None, max_length=100),
    service: Optional[str] = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    try:
        svc = get_content_db_service()
        rows, total = svc.list_case_studies(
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
        LOGGER.error(f"Error listing all case studies: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve case studies")


@router.post("/seed", summary="Seed case studies from inline dataset")
def seed_case_studies_endpoint() -> dict:
    try:
        from admins.services.seed_data import seed_case_studies
        svc = get_content_db_service()
        result = seed_case_studies(svc)
        return {"message": "Case studies seeded successfully", **result}
    except Exception as e:
        LOGGER.error(f"Error seeding case studies: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to seed case studies")


@router.get("/{slug}", summary="Get case study by slug")
def get_case_study_by_slug(slug: str) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_case_study_by_slug(slug)
        if not row:
            row = svc.get_case_study_by_page(slug)
        if not row:
            raise HTTPException(status_code=404, detail=f"Case study '{slug}' not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving case study {slug}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve case study")


@router.get("/page/{page_name}", summary="Get case study by page identifier")
def get_case_study_by_page(page_name: str) -> dict:
    try:
        svc = get_content_db_service()
        row = svc.get_case_study_by_page(page_name)
        if not row:
            raise HTTPException(status_code=404, detail=f"Case study with page '{page_name}' not found")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error retrieving case study by page {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve case study")


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create new case study")
def create_case_study(payload: CaseStudyCreate) -> dict:
    try:
        svc = get_content_db_service()
        data = payload.model_dump(by_alias=False)
        if hasattr(data.get("meta"), "model_dump"):
            data["meta"] = data["meta"].model_dump(by_alias=False)
        row = svc.create_case_study(data)
        return _to_response(row)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    except Exception as e:
        if "duplicate key" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=409, detail=f"Case study with page '{payload.page}' already exists")
        LOGGER.error(f"Error creating case study: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create case study")


@router.put("/{page_name}", summary="Update case study by page identifier")
def update_case_study(page_name: str, payload: CaseStudyUpdate) -> dict:
    try:
        svc = get_content_db_service()
        if not svc.get_case_study_by_page(page_name):
            raise HTTPException(status_code=404, detail=f"Case study with page '{page_name}' not found")
        data = payload.model_dump(by_alias=False, exclude_none=True)
        if "meta" in data and hasattr(data["meta"], "model_dump"):
            data["meta"] = data["meta"].model_dump(by_alias=False)
        row = svc.update_case_study(page_name, data)
        if not row:
            raise HTTPException(status_code=500, detail="Update failed")
        return _to_response(row)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error updating case study {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update case study")


@router.delete("/{page_name}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete case study")
def delete_case_study(page_name: str) -> Response:
    try:
        svc = get_content_db_service()
        if not svc.delete_case_study(page_name):
            raise HTTPException(status_code=404, detail=f"Case study with page '{page_name}' not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting case study {page_name}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete case study")
