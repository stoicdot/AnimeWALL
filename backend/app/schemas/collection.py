"""Schemas for curated collections."""
from uuid import UUID
from pydantic import BaseModel, Field, HttpUrl
from app.schemas.wallpaper import WallpaperRead


class CollectionCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    title: str = Field(min_length=2, max_length=160)
    kanji: str | None = Field(default=None, max_length=80)
    subtitle: str | None = Field(default=None, max_length=180)
    description: str | None = Field(default=None, max_length=3000)
    curator_note: str | None = Field(default=None, max_length=3000)
    cover_path: str | None = Field(default=None, max_length=500)
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True


class CollectionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    kanji: str | None = Field(default=None, max_length=80)
    subtitle: str | None = Field(default=None, max_length=180)
    description: str | None = Field(default=None, max_length=3000)
    curator_note: str | None = Field(default=None, max_length=3000)
    cover_path: str | None = Field(default=None, max_length=500)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class CollectionWallpaperInput(BaseModel):
    wallpaper_public_id: str = Field(min_length=1, max_length=80)
    sort_order: int = Field(default=0, ge=0)


class CollectionRead(BaseModel):
    id: UUID
    slug: str
    title: str
    kanji: str | None = None
    subtitle: str | None = None
    description: str | None = None
    curator_note: str | None = None
    cover_url: str | None = None
    wallpaper_count: int = 0
    wallpapers: list[WallpaperRead] = Field(default_factory=list)


class CollectionListResponse(BaseModel):
    data: list[CollectionRead]


class CollectionDetailResponse(BaseModel):
    data: CollectionRead
