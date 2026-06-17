"""Pydantic schemas for Case Studies, Insights, Pages, Users, Forms."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ─── Shared enums ──────────────────────────────────────────────────────────────


class FormType(str, Enum):
    CAREERS = "Careers"
    CONTACT_US = "ContactUs"


# ─── Case Study schemas ────────────────────────────────────────────────────────


class CaseStudyMeta(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=500)
    canonical_path: str = Field(..., alias="canonicalPath", pattern=r"^/[a-z0-9-/]+$")
    og_image_url: str = Field(..., alias="ogImageUrl")

    model_config = ConfigDict(populate_by_name=True)


class CaseStudy(BaseModel):
    page: str = Field(..., min_length=1, max_length=255, pattern=r"^[a-z0-9-]+$")
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: int = Field(default=1, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    tag_line: Optional[str] = Field(None, max_length=200, alias="tagLine")
    meta: CaseStudyMeta = Field(...)
    sections: list[dict] = Field(..., min_length=1)
    is_published: bool = Field(default=False, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("page", "slug")
    @classmethod
    def validate_slug_format(cls, v: Optional[str]) -> Optional[str]:
        if v and not re.match(r"^[a-z0-9-]+$", v):
            raise ValueError("Must contain only lowercase letters, numbers, and hyphens")
        return v


class CaseStudyCreate(CaseStudy):
    pass


class CaseStudyUpdate(BaseModel):
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: Optional[int] = Field(None, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    tag_line: Optional[str] = Field(None, max_length=200, alias="tagLine")
    meta: Optional[CaseStudyMeta] = None
    sections: Optional[list[dict]] = None
    is_published: Optional[bool] = Field(None, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)


class CaseStudyResponse(CaseStudy):
    id: int = Field(...)
    created_at: datetime = Field(..., alias="createdAt")
    updated_at: datetime = Field(..., alias="updatedAt")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# ─── Page schemas ──────────────────────────────────────────────────────────────


class Page(BaseModel):
    page: str = Field(..., min_length=1, max_length=255, pattern=r"^[a-z0-9-]+$")
    version: int = Field(default=1, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    meta: dict = Field(...)
    sections: list[dict] = Field(default_factory=list)
    section_gap_px: str = Field(default="40", alias="sectionGapPx", max_length=50)
    is_published: bool = Field(default=False, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("page")
    @classmethod
    def validate_page_format(cls, v: str) -> str:
        if not re.match(r"^[a-z0-9-]+$", v):
            raise ValueError("Must contain only lowercase letters, numbers, and hyphens")
        return v


class PageCreate(Page):
    pass


class PageUpdate(BaseModel):
    version: Optional[int] = Field(None, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    meta: Optional[dict] = None
    sections: Optional[list[dict]] = None
    section_gap_px: Optional[str] = Field(None, alias="sectionGapPx", max_length=50)
    is_published: Optional[bool] = Field(None, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)


class PageResponse(Page):
    id: int = Field(...)
    created_at: datetime = Field(..., alias="createdAt")
    updated_at: datetime = Field(..., alias="updatedAt")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# ─── Insight schemas ───────────────────────────────────────────────────────────


class InsightMeta(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=500)
    canonical_path: str = Field(..., alias="canonicalPath", pattern=r"^/[a-z0-9-/]+$")

    model_config = ConfigDict(populate_by_name=True)


class Insight(BaseModel):
    page: str = Field(..., min_length=1, max_length=255, pattern=r"^[a-z0-9-]+$")
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: int = Field(default=1, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    meta: InsightMeta = Field(...)
    sections: list[dict] = Field(..., min_length=1)
    is_published: bool = Field(default=False, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("page", "slug")
    @classmethod
    def validate_slug_format(cls, v: Optional[str]) -> Optional[str]:
        if v and not re.match(r"^[a-z0-9-]+$", v):
            raise ValueError("Must contain only lowercase letters, numbers, and hyphens")
        return v


class InsightCreate(Insight):
    pass


class InsightUpdate(BaseModel):
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: Optional[int] = Field(None, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    meta: Optional[InsightMeta] = None
    sections: Optional[list[dict]] = None
    is_published: Optional[bool] = Field(None, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)


class InsightResponse(Insight):
    id: int = Field(...)
    created_at: datetime = Field(..., alias="createdAt")
    updated_at: datetime = Field(..., alias="updatedAt")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# ─── User schemas ──────────────────────────────────────────────────────────────


class User(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100, alias="firstName")
    last_name: str = Field(..., min_length=1, max_length=100, alias="lastName")
    emailid: str = Field(..., min_length=5, max_length=255)
    password_hash: str = Field(..., min_length=1, alias="passwordHash")
    contact_number: Optional[str] = Field(None, max_length=20, alias="contactNumber")
    role: str = Field(default="user", max_length=50)
    isactive: bool = Field(default=True)
    created_by: Optional[int] = Field(None, alias="createdBy")
    updated_by: Optional[int] = Field(None, alias="updatedBy")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("emailid")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
            raise ValueError("Invalid email address format")
        return v.lower()


class UserCreate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100, alias="firstName")
    last_name: str = Field(..., min_length=1, max_length=100, alias="lastName")
    emailid: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=100)
    contact_number: Optional[str] = Field(None, max_length=20, alias="contactNumber")
    role: str = Field(default="user", max_length=50)
    isactive: bool = Field(default=True)
    created_by: Optional[int] = Field(None, alias="createdBy")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("emailid")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
            raise ValueError("Invalid email address format")
        return v.lower()


class UserUpdate(BaseModel):
    first_name: Optional[str] = Field(None, min_length=1, max_length=100, alias="firstName")
    last_name: Optional[str] = Field(None, min_length=1, max_length=100, alias="lastName")
    emailid: Optional[str] = Field(None, min_length=5, max_length=255)
    password: Optional[str] = Field(None, min_length=8, max_length=100)
    contact_number: Optional[str] = Field(None, max_length=20, alias="contactNumber")
    role: Optional[str] = Field(None, max_length=50)
    isactive: Optional[bool] = None
    updated_by: Optional[int] = Field(None, alias="updatedBy")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("emailid")
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
            raise ValueError("Invalid email address format")
        return v.lower()


class UserResponse(BaseModel):
    userid: int = Field(...)
    first_name: str = Field(..., alias="firstName")
    last_name: str = Field(..., alias="lastName")
    emailid: str
    contact_number: Optional[str] = Field(None, alias="contactNumber")
    role: str = Field(default="user")
    isactive: bool
    created_by: Optional[int] = Field(None, alias="createdBy")
    updated_by: Optional[int] = Field(None, alias="updatedBy")
    created_on: datetime = Field(..., alias="createdOn")
    updated_on: datetime = Field(..., alias="updatedOn")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


# ─── Authentication schemas ────────────────────────────────────────────────────


class LoginRequest(BaseModel):
    emailid: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=100)

    model_config = ConfigDict(populate_by_name=True)


class LoginResponse(BaseModel):
    access_token: str = Field(..., alias="accessToken")
    token_type: str = Field(default="bearer", alias="tokenType")
    user: UserResponse = Field(...)

    model_config = ConfigDict(populate_by_name=True)


class LogoutResponse(BaseModel):
    message: str = Field(...)

    model_config = ConfigDict(populate_by_name=True)


# ─── Form schemas ──────────────────────────────────────────────────────────────


class FormBase(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200, alias="fullName")
    email_id: str = Field(..., min_length=5, max_length=255, alias="emailId")
    phone_number: Optional[str] = Field(None, max_length=30, alias="phoneNumber")
    function: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=200)
    region: Optional[str] = Field(None, max_length=200)
    file_path: Optional[str] = Field(None, max_length=500, alias="filePath")
    area_of_interest: Optional[str] = Field(None, max_length=500, alias="areaOfInterest")
    how_can_we_help_you: Optional[str] = Field(None, alias="howCanWeHelpYou")
    is_agreement: bool = Field(default=False, alias="isAgreement")
    form_type: FormType = Field(..., alias="formType")
    is_active: bool = Field(default=True, alias="isActive")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("email_id")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
            raise ValueError("Invalid email address format")
        return v.lower()


class FormCreate(FormBase):
    created_by: Optional[int] = Field(None, alias="createdBy")

    model_config = ConfigDict(populate_by_name=True)


class FormUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=200, alias="fullName")
    email_id: Optional[str] = Field(None, min_length=5, max_length=255, alias="emailId")
    phone_number: Optional[str] = Field(None, max_length=30, alias="phoneNumber")
    function: Optional[str] = Field(None, max_length=200)
    location: Optional[str] = Field(None, max_length=200)
    region: Optional[str] = Field(None, max_length=200)
    file_path: Optional[str] = Field(None, max_length=500, alias="filePath")
    area_of_interest: Optional[str] = Field(None, max_length=500, alias="areaOfInterest")
    how_can_we_help_you: Optional[str] = Field(None, alias="howCanWeHelpYou")
    is_agreement: Optional[bool] = Field(None, alias="isAgreement")
    form_type: Optional[FormType] = Field(None, alias="formType")
    is_active: Optional[bool] = Field(None, alias="isActive")
    updated_by: Optional[int] = Field(None, alias="updatedBy")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("email_id")
    @classmethod
    def validate_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", v):
            raise ValueError("Invalid email address format")
        return v.lower()


class FormResponse(FormBase):
    id: int = Field(...)
    created_by: Optional[int] = Field(None, alias="createdBy")
    created_on: datetime = Field(..., alias="createdOn")
    updated_by: Optional[int] = Field(None, alias="updatedBy")
    updated_on: datetime = Field(..., alias="updatedOn")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class ApplicationSettingsCreate(BaseModel):
    is_ai_bot_running: bool = Field(default=True, alias="isAiBotRunning")
    created_by: Optional[int] = Field(None, alias="createdBy")
    is_active: bool = Field(default=True, alias="isActive")

    model_config = ConfigDict(populate_by_name=True)


class ApplicationSettingsUpdate(BaseModel):
    is_ai_bot_running: Optional[bool] = Field(None, alias="isAiBotRunning")
    updated_by: Optional[int] = Field(None, alias="updatedBy")
    is_active: Optional[bool] = Field(None, alias="isActive")

    model_config = ConfigDict(populate_by_name=True)


class ApplicationSettingsResponse(BaseModel):
    id: int = Field(...)
    is_ai_bot_running: bool = Field(..., alias="isAiBotRunning")
    created_by: Optional[int] = Field(None, alias="createdBy")
    updated_by: Optional[int] = Field(None, alias="updatedBy")
    created_on: datetime = Field(..., alias="createdOn")
    updated_on: datetime = Field(..., alias="updatedOn")
    is_active: bool = Field(..., alias="isActive")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)


class AcceleratorMeta(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(..., min_length=1, max_length=500)
    canonical_path: str = Field(..., alias="canonicalPath", pattern=r"^/[a-z0-9-/]+$")

    model_config = ConfigDict(populate_by_name=True)


class Accelerator(BaseModel):
    page: str = Field(..., min_length=1, max_length=255, pattern=r"^[a-z0-9-]+$")
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: int = Field(default=1, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    meta: AcceleratorMeta = Field(...)
    sections: list[dict] = Field(..., min_length=1)
    is_published: bool = Field(default=False, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("page", "slug")
    @classmethod
    def validate_slug_format(cls, v: Optional[str]) -> Optional[str]:
        if v and not re.match(r"^[a-z0-9-]+$", v):
            raise ValueError("Must contain only lowercase letters, numbers, and hyphens")
        return v


class AcceleratorCreate(Accelerator):
    pass


class AcceleratorUpdate(BaseModel):
    slug: Optional[str] = Field(None, max_length=255, pattern=r"^[a-z0-9-]*$")
    version: Optional[int] = Field(None, ge=1)
    tags: Optional[str] = Field(None, max_length=500)
    industry: Optional[str] = Field(None, max_length=100)
    service: Optional[str] = Field(None, max_length=100)
    meta: Optional[AcceleratorMeta] = None
    sections: Optional[list[dict]] = None
    is_published: Optional[bool] = Field(None, alias="isPublished")

    model_config = ConfigDict(populate_by_name=True)


class AcceleratorResponse(Accelerator):
    id: int = Field(...)
    created_at: datetime = Field(..., alias="createdAt")
    updated_at: datetime = Field(..., alias="updatedAt")

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)

