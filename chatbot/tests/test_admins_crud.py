from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from admins.api.auth import get_current_user
from chatbot.main import app

client = TestClient(app)


def test_application_settings_endpoints():
    mock_db = MagicMock()
    mock_db.create_application_setting.return_value = {
        "id": 1,
        "is_ai_bot_running": True,
        "created_by": 2,
        "updated_by": None,
        "created_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "is_active": True,
    }
    mock_db.get_application_setting_by_id.return_value = {
        "id": 1,
        "is_ai_bot_running": True,
        "created_by": 2,
        "updated_by": None,
        "created_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "is_active": True,
    }
    mock_db.list_application_settings.return_value = (
        [
            {
                "id": 1,
                "is_ai_bot_running": True,
                "created_by": 2,
                "updated_by": None,
                "created_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
                "updated_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
                "is_active": True,
            }
        ],
        1,
    )
    mock_db.update_application_setting.return_value = {
        "id": 1,
        "is_ai_bot_running": False,
        "created_by": 2,
        "updated_by": 2,
        "created_on": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_on": datetime(2026, 6, 16, 13, 0, tzinfo=timezone.utc),
        "is_active": True,
    }
    mock_db.delete_application_setting.return_value = True

    mock_current_user = {
        "userid": 2,
        "emailid": "admin@technossus.com",
        "isactive": True,
        "role": "admin",
    }

    app.dependency_overrides[get_current_user] = lambda: mock_current_user

    try:
        with patch("admins.api.application_settings.get_content_db_service", return_value=mock_db):
            headers = {"Authorization": "Bearer fake_token"}

            response = client.post(
                "/api/application-settings",
                json={"isAiBotRunning": True, "isActive": True},
                headers=headers,
            )
            assert response.status_code == 201
            assert response.json()["isAiBotRunning"] is True

            response = client.get("/api/application-settings", headers=headers)
            assert response.status_code == 200
            assert response.json()["pagination"]["total"] == 1

            response = client.get("/api/application-settings/1", headers=headers)
            assert response.status_code == 200
            assert response.json()["id"] == 1

            response = client.put(
                "/api/application-settings/1",
                json={"isAiBotRunning": False},
                headers=headers,
            )
            assert response.status_code == 200
            assert response.json()["isAiBotRunning"] is False

            response = client.delete("/api/application-settings/1", headers=headers)
            assert response.status_code == 204
    finally:
        app.dependency_overrides.clear()


def test_accelerators_endpoints():
    mock_db = MagicMock()
    mock_db.create_accelerator.return_value = {
        "id": 10,
        "page": "accelerator-1",
        "slug": "acc-1",
        "version": 1,
        "tags": "tag",
        "industry": "IT",
        "service": "cloud",
        "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
        "sections": [{"template": "TEMPL", "id": "sec-1"}],
        "is_published": True,
        "created_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
    }
    mock_db.get_accelerator_by_slug.return_value = {
        "id": 10,
        "page": "accelerator-1",
        "slug": "acc-1",
        "version": 1,
        "tags": "tag",
        "industry": "IT",
        "service": "cloud",
        "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
        "sections": [{"template": "TEMPL", "id": "sec-1"}],
        "is_published": True,
        "created_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
    }
    mock_db.list_accelerators.return_value = (
        [
            {
                "id": 10,
                "page": "accelerator-1",
                "slug": "acc-1",
                "version": 1,
                "tags": "tag",
                "industry": "IT",
                "service": "cloud",
                "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
                "sections": [{"template": "TEMPL", "id": "sec-1"}],
                "is_published": True,
                "created_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
            }
        ],
        1,
    )
    mock_db.update_accelerator.return_value = {
        "id": 10,
        "page": "accelerator-1",
        "slug": "acc-1",
        "version": 2,
        "tags": "tag",
        "industry": "IT",
        "service": "cloud",
        "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
        "sections": [{"template": "TEMPL", "id": "sec-1"}],
        "is_published": True,
        "created_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 16, 13, 0, tzinfo=timezone.utc),
    }
    mock_db.get_accelerator_by_page.return_value = {
        "id": 10,
        "page": "accelerator-1",
        "slug": "acc-1",
        "version": 1,
        "tags": "tag",
        "industry": "IT",
        "service": "cloud",
        "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
        "sections": [{"template": "TEMPL", "id": "sec-1"}],
        "is_published": True,
        "created_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 6, 16, 12, 0, tzinfo=timezone.utc),
    }
    mock_db.delete_accelerator.return_value = True

    try:
        with patch("admins.api.accelerators.get_content_db_service", return_value=mock_db):
            response = client.post(
                "/api/accelerators",
                json={
                    "page": "accelerator-1",
                    "slug": "acc-1",
                    "version": 1,
                    "tags": "tag",
                    "industry": "IT",
                    "service": "cloud",
                    "meta": {"title": "title", "description": "desc", "canonicalPath": "/acc-1"},
                    "sections": [{"template": "TEMPL", "id": "sec-1"}],
                    "isPublished": True,
                },
            )
            assert response.status_code == 201

            response = client.get("/api/accelerators")
            assert response.status_code == 200
            assert response.json()["pagination"]["total"] == 1

            response = client.get("/api/accelerators/acc-1")
            assert response.status_code == 200
            assert response.json()["slug"] == "acc-1"

            response = client.put(
                "/api/accelerators/accelerator-1",
                json={"version": 2},
            )
            assert response.status_code == 200

            response = client.delete("/api/accelerators/accelerator-1")
            assert response.status_code == 204
    finally:
        app.dependency_overrides.clear()


def test_performance_optimization_insights():
    mock_db = MagicMock()
    mock_db.list_insights.return_value = ([], 0)
    with patch("admins.api.insights.get_content_db_service", return_value=mock_db):
        response = client.get("/api/insights")
        assert response.status_code == 200
        assert response.json()["pagination"]["total"] == 0
        assert mock_db.list_insights.call_count == 1
        assert mock_db.count_insights.call_count == 0


def test_performance_optimization_case_studies():
    mock_db = MagicMock()
    mock_db.list_case_studies.return_value = ([], 0)
    with patch("admins.api.case_studies.get_content_db_service", return_value=mock_db):
        response = client.get("/api/case-studies")
        assert response.status_code == 200
        assert response.json()["pagination"]["total"] == 0
        assert mock_db.list_case_studies.call_count == 1
        assert mock_db.count_case_studies.call_count == 0


def test_logo_absolute_path_resolving():
    from pathlib import Path
    from admins.services.email_service import _has_logo
    logo_path = Path(__file__).resolve().parents[2] / "uploads" / "logo.png"
    assert logo_path.exists() is True
    assert _has_logo() is True
