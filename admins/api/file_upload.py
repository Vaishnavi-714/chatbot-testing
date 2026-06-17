"""File Upload API — 5 endpoints under /api/files."""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status

from admins.services.file_service import get_file_service

LOGGER = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/files",
    tags=["files"],
    responses={500: {"description": "Internal server error"}},
)


@router.post("/upload", status_code=status.HTTP_201_CREATED, summary="Upload a single file")
async def upload_file(
    file: UploadFile = File(...),
    subfolder: Optional[str] = Query(None),
    file_type: str = Query("all"),
) -> dict:
    try:
        file_service = get_file_service()
        if not file.filename:
            raise HTTPException(status_code=400, detail="File must have a filename")
        content = await file.read()
        is_valid, error_message = file_service.validate_file(
            filename=file.filename, file_size=len(content), allowed_types=file_type
        )
        if not is_valid:
            raise HTTPException(status_code=400, detail=error_message or "File validation failed")
        unique_filename = file_service.generate_unique_filename(file.filename)
        file_info = await file_service.save_file(
            file_content=content, filename=unique_filename, subfolder=subfolder
        )
        return {"message": "File uploaded successfully", "file": file_info}
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error uploading file: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to upload file")


@router.post("/upload-multiple", status_code=status.HTTP_201_CREATED, summary="Upload multiple files")
async def upload_multiple_files(
    files: list[UploadFile] = File(...),
    subfolder: Optional[str] = Query(None),
    file_type: str = Query("all"),
) -> dict:
    try:
        file_service = get_file_service()
        uploaded_files = []
        failed_files = []
        for file in files:
            filename = file.filename or "unknown"
            try:
                if not file.filename:
                    failed_files.append({"filename": "unknown", "error": "File must have a filename"})
                    continue
                content = await file.read()
                is_valid, error_message = file_service.validate_file(
                    filename=filename, file_size=len(content), allowed_types=file_type
                )
                if not is_valid:
                    failed_files.append({"filename": filename, "error": error_message or "Validation failed"})
                    continue
                unique_filename = file_service.generate_unique_filename(filename)
                file_info = await file_service.save_file(
                    file_content=content, filename=unique_filename, subfolder=subfolder
                )
                uploaded_files.append(file_info)
            except Exception as e:
                failed_files.append({"filename": filename, "error": str(e)})
        return {
            "message": f"Uploaded {len(uploaded_files)} of {len(files)} files",
            "uploaded": uploaded_files,
            "failed": failed_files,
            "summary": {"total": len(files), "successful": len(uploaded_files), "failed": len(failed_files)},
        }
    except Exception as e:
        LOGGER.error(f"Error in batch upload: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to process file uploads")


@router.delete("/{filename}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete file from disk")
async def delete_file(filename: str) -> Response:
    try:
        file_service = get_file_service()
        if not file_service.get_file_info(filename):
            raise HTTPException(status_code=404, detail=f"File not found: {filename}")
        if not file_service.delete_file(filename):
            raise HTTPException(status_code=500, detail="Failed to delete file")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error deleting file {filename}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete file")


@router.get("", summary="List all uploaded files")
async def list_files(
    subfolder: Optional[str] = Query(None),
    extension: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
) -> dict:
    try:
        file_service = get_file_service()
        files = file_service.list_files(subfolder=subfolder, extension=extension)[:limit]
        return {"files": files, "count": len(files)}
    except Exception as e:
        LOGGER.error(f"Error listing files: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to list files")


@router.get("/{filename}/info", summary="Get file metadata")
async def get_file_info(filename: str) -> dict:
    try:
        file_service = get_file_service()
        file_info = file_service.get_file_info(filename)
        if not file_info:
            raise HTTPException(status_code=404, detail=f"File not found: {filename}")
        return file_info
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.error(f"Error getting file info for {filename}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get file information")
