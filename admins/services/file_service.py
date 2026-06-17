"""File upload and management service."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

LOGGER = logging.getLogger(__name__)

# On Azure with WEBSITE_RUN_FROM_PACKAGE=1 the wwwroot filesystem is read-only.
# UPLOADS_DIR app setting redirects writes to /home/uploads (persistent storage).
# Falls back to the project-relative "uploads/" for local development.
UPLOAD_DIR = Path(os.environ.get("UPLOADS_DIR", "uploads"))
ALLOWED_EXTENSIONS = {
    "images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"},
    "documents": {".pdf", ".doc", ".docx", ".txt", ".md"},
    "all": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".doc", ".docx", ".txt", ".md"},
}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


class FileService:
    """Handles file upload, storage, and deletion operations."""

    def __init__(self, upload_dir: Optional[Path] = None) -> None:
        self.upload_dir = upload_dir or UPLOAD_DIR
        self._ensure_upload_directory()

    def _ensure_upload_directory(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def validate_file(
        self,
        filename: str,
        file_size: int,
        allowed_types: str = "all",
        max_size: Optional[int] = None,
    ) -> tuple[bool, Optional[str]]:
        file_ext = Path(filename).suffix.lower()
        allowed_exts = ALLOWED_EXTENSIONS.get(allowed_types, ALLOWED_EXTENSIONS["all"])
        if file_ext not in allowed_exts:
            return False, f"File type {file_ext} not allowed. Allowed types: {', '.join(allowed_exts)}"
        max_allowed = max_size or MAX_FILE_SIZE
        if file_size > max_allowed:
            return False, f"File size {file_size} bytes exceeds maximum {max_allowed} bytes"
        return True, None

    def generate_unique_filename(self, original_filename: str) -> str:
        file_ext = Path(original_filename).suffix.lower()
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        safe_name = "".join(
            c for c in Path(original_filename).stem if c.isalnum() or c in ("-", "_")
        )[:50]
        return f"{timestamp}_{safe_name}{file_ext}"

    async def save_file(
        self,
        file_content: bytes,
        filename: str,
        subfolder: Optional[str] = None,
    ) -> dict:
        if subfolder:
            save_dir = self.upload_dir / subfolder
            save_dir.mkdir(parents=True, exist_ok=True)
        else:
            save_dir = self.upload_dir
        file_path = save_dir / filename
        try:
            with open(file_path, "wb") as f:
                f.write(file_content)
            file_size = len(file_content)
            relative_path = file_path.relative_to(self.upload_dir)
            return {
                "filename": filename,
                "path": str(relative_path),
                "url": f"/uploads/{relative_path}",
                "size": file_size,
                "absolute_path": str(file_path.absolute()),
            }
        except Exception as e:
            LOGGER.error(f"Error saving file {filename}: {e}", exc_info=True)
            raise

    def delete_file(self, file_path: str) -> bool:
        try:
            full_path = self.upload_dir / file_path
            if not str(full_path.resolve()).startswith(str(self.upload_dir.resolve())):
                LOGGER.warning(f"Attempted to delete file outside upload directory: {file_path}")
                return False
            if not full_path.exists():
                return False
            full_path.unlink()
            return True
        except Exception as e:
            LOGGER.error(f"Error deleting file {file_path}: {e}", exc_info=True)
            return False

    def get_file_info(self, file_path: str) -> Optional[dict]:
        try:
            full_path = self.upload_dir / file_path
            if not full_path.exists():
                return None
            stat = full_path.stat()
            return {
                "filename": full_path.name,
                "path": file_path,
                "url": f"/uploads/{file_path}",
                "size": stat.st_size,
                "created_at": stat.st_ctime,
                "modified_at": stat.st_mtime,
            }
        except Exception as e:
            LOGGER.error(f"Error getting file info for {file_path}: {e}", exc_info=True)
            return None

    def list_files(
        self,
        subfolder: Optional[str] = None,
        extension: Optional[str] = None,
    ) -> list[dict]:
        try:
            search_dir = self.upload_dir / subfolder if subfolder else self.upload_dir
            if not search_dir.exists():
                return []
            files = []
            for fp in search_dir.rglob("*"):
                if fp.is_file():
                    if extension and fp.suffix.lower() != extension.lower():
                        continue
                    relative_path = fp.relative_to(self.upload_dir)
                    stat = fp.stat()
                    files.append({
                        "filename": fp.name,
                        "path": str(relative_path),
                        "url": f"/uploads/{relative_path}",
                        "size": stat.st_size,
                        "created_at": stat.st_ctime,
                        "modified_at": stat.st_mtime,
                    })
            return sorted(files, key=lambda x: x["modified_at"], reverse=True)
        except Exception as e:
            LOGGER.error(f"Error listing files: {e}", exc_info=True)
            return []


def get_file_service() -> FileService:
    return FileService()
