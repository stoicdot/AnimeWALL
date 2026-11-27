"""Authenticated server-side favorites."""
from fastapi import APIRouter, Depends, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import APIError
from app.database import get_db
from app.dependencies import get_current_user
from app.models.category import Category
from app.models.favorite import Favorite
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.schemas.favorite import FavoriteListResponse, FavoriteMutationResponse, FavoriteRead
from app.services.serializers import wallpaper_to_read

router = APIRouter(prefix="/favorites", tags=["Favorites"])


@router.get("", response_model=FavoriteListResponse)
async def list_favorites(session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> FavoriteListResponse:
    stmt = select(Favorite, Wallpaper).join(Wallpaper, Wallpaper.id == Favorite.wallpaper_id).join(Category, Wallpaper.category_id == Category.id).options(
        selectinload(Wallpaper.assets), selectinload(Wallpaper.category)
    ).where(
        Favorite.user_id == current_user.id, Category.is_active.is_(True), Wallpaper.is_active.is_(True),
        Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None),
    ).order_by(Favorite.created_at.desc())
    rows = (await session.execute(stmt)).all()
    data = [FavoriteRead(id=favorite.id, created_at=favorite.created_at, wallpaper=wallpaper_to_read(wallpaper)) for favorite, wallpaper in rows]
    return FavoriteListResponse(data=data, total=len(data))


@router.post("/{public_id}", response_model=FavoriteMutationResponse, status_code=status.HTTP_200_OK)
async def add_favorite(public_id: str, session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> FavoriteMutationResponse:
    wallpaper = await session.scalar(select(Wallpaper).join(Category, Wallpaper.category_id == Category.id).where(
        Category.is_active.is_(True), Wallpaper.public_id == public_id,
        Wallpaper.is_active.is_(True), Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None),
    ))
    if wallpaper is None:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    existing = await session.scalar(select(Favorite).where(Favorite.user_id == current_user.id, Favorite.wallpaper_id == wallpaper.id))
    if existing is None:
        session.add(Favorite(user_id=current_user.id, wallpaper_id=wallpaper.id))
        try:
            await session.execute(update(Wallpaper).where(Wallpaper.id == wallpaper.id).values(favorite_count=Wallpaper.favorite_count + 1))
            await session.commit()
        except IntegrityError:
            await session.rollback()  # A concurrent duplicate request is treated as idempotent.
    return FavoriteMutationResponse(data={"public_id": public_id, "favorited": True})


@router.delete("/{public_id}", response_model=FavoriteMutationResponse)
async def remove_favorite(public_id: str, session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> FavoriteMutationResponse:
    wallpaper = await session.scalar(select(Wallpaper).where(Wallpaper.public_id == public_id))
    if wallpaper is None:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    favorite = await session.scalar(select(Favorite).where(Favorite.user_id == current_user.id, Favorite.wallpaper_id == wallpaper.id))
    if favorite is not None:
        await session.delete(favorite)
        await session.execute(update(Wallpaper).where(Wallpaper.id == wallpaper.id, Wallpaper.favorite_count > 0).values(favorite_count=Wallpaper.favorite_count - 1))
        await session.commit()
    return FavoriteMutationResponse(data={"public_id": public_id, "favorited": False})
