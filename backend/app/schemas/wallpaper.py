"""Pydantic schemas for wallpaper browsing, submissions and admin actions."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class WallpaperCreate(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    anime_name: str = Field(min_length=1, max_length=120)
    artist_name: str | None = Field(default=None, max_length=120)
    category_id: UUID
    width: int = Field(gt=0, le=30000)
    height: int = Field(gt=0, le=30000)
    aspect_ratio: str = Field(min_length=1, max_length=16)
    resolution_label: str = Field(min_length=1, max_length=80)
    orientation: Literal["landscape", "portrait", "ultrawide"]
    license_name: str = Field(min_length=1, max_length=100)
    license_url: HttpUrl | None = None
    attribution_text: str | None = Field(default=None, max_length=2000)
    source_url: HttpUrl | None = None
    tags: list[str] = Field(default_factory=list, max_length=30)
    colors: list[str] = Field(default_factory=list, max_length=10)


class WallpaperPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    anime_name: str | None = Field(default=None, min_length=1, max_length=120)
    artist_name: str | None = Field(default=None, max_length=120)
    category_id: UUID | None = None
    license_name: str | None = Field(default=None, min_length=1, max_length=100)
    license_url: HttpUrl | None = None
    attribution_text: str | None = Field(default=None, max_length=2000)
    source_url: HttpUrl | None = None
    tags: list[str] | None = Field(default=None, max_length=30)
    colors: list[str] | None = Field(default=None, max_length=10)
    is_featured: bool | None = None
    is_active: bool | None = None


class WallpaperAssetRead(BaseModel):
    variant: str
    url: str | None = None
    width: int
    height: int
    content_type: str
    size_bytes: int


class WallpaperRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    public_id: str
    title: str
    description: str | None = None
    anime_name: str
    artist_name: str | None = None
    category_id: UUID
    category_name: str | None = None
    category_slug: str | None = None
    width: int
    height: int
    aspect_ratio: str
    resolution_label: str
    orientation: str
    license_name: str
    license_url: str | None = None
    attribution_text: str | None = None
    source_url: str | None = None
    is_featured: bool = False
    download_count: int = 0
    favorite_count: int = 0
    view_count: int = 0
    tags: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    image_url: str | None = None
    thumbnail_url: str | None = None
    preview_url: str | None = None
    assets: list[WallpaperAssetRead] = Field(default_factory=list)
    # Frontend-friendly compatibility aliases; canonical fields remain above.
    anime: str | None = None
    artist: str | None = None
    category: str | None = None
    image: str | None = None
    thumb: str | None = None
    likes: int | None = None
    downloads: int | None = None
    views: int | None = None


class WallpaperListResponse(BaseModel):
    data: list[WallpaperRead]
    total: int
    page: int = 1
    page_size: int = 20
    pages: int = 0
    has_next: bool = False
    has_previous: bool = False


class WallpaperDetailResponse(BaseModel):
    data: WallpaperRead


class WallpaperFiltersResponse(BaseModel):
    data: dict[str, list[str]]


class DownloadRequest(BaseModel):
    variant: Literal["original", "2k", "1080p", "mobile"] = "original"


class DownloadResponse(BaseModel):
    data: dict[str, str | int]


class ModerationRequest(BaseModel):
    action: Literal["approve", "reject", "request_info"]
    reviewer_note: str | None = Field(default=None, max_length=3000)

    @model_validator(mode="after")
    def validate_note_for_negative_or_hold(self):
        if self.action in {"reject", "request_info"} and not (self.reviewer_note and self.reviewer_note.strip()):
            raise ValueError(f"reviewer_note is required when action is '{self.action}'.")
        return self


class RightsRecordCreate(BaseModel):
    rights_type: Literal["artwork", "character_ip", "trademark", "other"]
    rights_holder_name: str = Field(min_length=1, max_length=200)
    license_name: str = Field(min_length=1, max_length=100)
    license_url: HttpUrl | None = None
    source_url: HttpUrl | None = None
    permission_evidence_path: str | None = Field(default=None, max_length=500)
    evidence_summary: str | None = Field(default=None, max_length=2000)
    public_display_allowed: bool = False
    commercial_use_allowed: bool = False
    downloads_allowed: bool = False
    modifications_allowed: bool = False
    attribution_required: bool = True
    required_credit: str | None = Field(default=None, max_length=2000)
    territory_scope: Literal["worldwide", "restricted", "unknown"] = "unknown"
    territory_details: str | None = Field(default=None, max_length=2000)
    granted_at: datetime | None = None
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_rights_dates(self):
        for field_name in ("granted_at", "expires_at"):
            value = getattr(self, field_name)
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError(f"{field_name} must include a timezone.")
        if self.granted_at and self.expires_at and self.expires_at <= self.granted_at:
            raise ValueError("expires_at must be later than granted_at.")
        return self


class RightsReviewRequest(BaseModel):
    status: Literal["verified", "rejected", "revoked"]
    review_notes: str | None = Field(default=None, max_length=3000)
    revocation_reason: str | None = Field(default=None, max_length=3000)
    rights_holder_name: str | None = Field(default=None, min_length=1, max_length=200)
    license_name: str | None = Field(default=None, min_length=1, max_length=100)
    license_url: HttpUrl | None = None
    source_url: HttpUrl | None = None
    evidence_summary: str | None = Field(default=None, max_length=2000)
    public_display_allowed: bool | None = None
    downloads_allowed: bool | None = None
    commercial_use_allowed: bool | None = None
    modifications_allowed: bool | None = None
    attribution_required: bool | None = None
    required_credit: str | None = Field(default=None, max_length=2000)
    territory_scope: Literal["worldwide", "restricted", "unknown"] | None = None
    territory_details: str | None = Field(default=None, max_length=2000)
    granted_at: datetime | None = None
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_review_dates(self):
        for field_name in ("granted_at", "expires_at"):
            value = getattr(self, field_name)
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError(f"{field_name} must include a timezone.")
        if self.granted_at and self.expires_at and self.expires_at <= self.granted_at:
            raise ValueError("expires_at must be later than granted_at.")
        if self.status == "rejected" and not (self.review_notes and self.review_notes.strip()):
            raise ValueError("review_notes is required when rejecting a rights record.")
        if self.status == "revoked" and not (
            (self.revocation_reason and self.revocation_reason.strip())
            or (self.review_notes and self.review_notes.strip())
        ):
            raise ValueError("revocation_reason or review_notes is required when revoking rights.")
        return self
