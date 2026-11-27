"""Favorite response schemas."""
from datetime import datetime
from uuid import UUID
from pydantic import BaseModel
from app.schemas.wallpaper import WallpaperRead


class FavoriteRead(BaseModel):
    id: UUID
    created_at: datetime
    wallpaper: WallpaperRead


class FavoriteListResponse(BaseModel):
    data: list[FavoriteRead]
    total: int


class FavoriteMutationResponse(BaseModel):
    data: dict[str, object]
