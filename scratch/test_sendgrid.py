import asyncio
import logging
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))

from admins.services.email_service import _get_settings, send_form_submission_emails
from admins.services.file_service import get_file_service

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

async def test_email():
    print("Loading settings...")
    settings = _get_settings()
    print(f"API Key: {settings.api_key[:10]}... (length={len(settings.api_key)})")

    file_service = get_file_service()
    original_filename = "dummy_resume.pdf"
    unique_filename = file_service.generate_unique_filename(original_filename)
    print(f"Generated filename: {unique_filename}")

    dummy_content = b"%PDF-1.4 dummy resume content"
    file_info = await file_service.save_file(
        file_content=dummy_content,
        filename=unique_filename
    )
    print(f"Saved file info: {file_info}")

    form_data = {
        "form_type": "careers",
        "full_name": "Test Careers with Timestamp Resume",
        "email_id": "puja.kumari@technossus.com",
        "phone_number": "+1234567890",
        "location": "New York, NY",
        "function": "Frontend Engineer",
        "file_path": file_info["absolute_path"]
    }

    print("\nSending email...")
    send_form_submission_emails(form_data)
    print("Done calling send_form_submission_emails.")

    file_service.delete_file(unique_filename)
    print(f"Cleaned up file: {unique_filename}")


if __name__ == "__main__":
    asyncio.run(test_email())
