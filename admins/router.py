"""Aggregates all admins sub-routers."""

from fastapi import APIRouter

from admins.api import (
    accelerators,
    application_settings,
    auth,
    case_studies,
    file_upload,
    forms,
    insights,
    pages,
    users,
)

admins_router = APIRouter()
admins_router.include_router(auth.router)
admins_router.include_router(case_studies.router)
admins_router.include_router(insights.router)
admins_router.include_router(pages.router)
admins_router.include_router(users.router)
admins_router.include_router(forms.router)
admins_router.include_router(file_upload.router)
admins_router.include_router(application_settings.router)
admins_router.include_router(accelerators.router)
