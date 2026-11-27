"""Request and response schemas for categories."""
from uuid import UUID
from pydantic import BaseModel, Field


class CategoryCreate(BaseModel):
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=100)
    kanji: str | None = Field(default=None, max_length=50)
    romaji: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=3000)
    cover_path: str | None = Field(default=None, max_length=500)
    accent_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True


class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    kanji: str | None = Field(default=None, max_length=50)
    romaji: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=3000)
    cover_path: str | None = Field(default=None, max_length=500)
    accent_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class CategoryRead(BaseModel):
    id: UUID
    slug: str
    name: str
    kanji: str | None = None
    romaji: str | None = None
    description: str | None = None
    accent_color: str | None = None
    sort_order: int = 0
    wallpaper_count: int = 0
    cover_url: str | None = None


class CategoryListResponse(BaseModel):
    data: list[CategoryRead]
