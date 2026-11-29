"""Collection queries and admin-side collection management helpers."""
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.models.collection import Collection, CollectionWallpaper
from app.models.wallpaper import Wallpaper
from app.schemas.collection import CollectionRead
from app.services.rights import is_wallpaper_publicly_displayable
from app.services.serializers import wallpaper_to_read
from app.services.storage import get_public_image_url
from app.core.config import settings


def collection_to_read(collection: Collection) -> CollectionRead:
    links = list(getattr(collection, "wallpaper_links", []) or [])
    visible = []
    for link in links:
        wallpaper = getattr(link, "wallpaper", None)
        if wallpaper and is_wallpaper_publicly_displayable(wallpaper):
            visible.append(wallpaper_to_read(wallpaper))
    cover_url = None
    if collection.cover_path:
        cover_url = get_public_image_url(bucket=settings.supabase_previews_bucket, object_path=collection.cover_path)
    return CollectionRead(
        id=collection.id, slug=collection.slug, title=collection.title,
        kanji=collection.kanji, subtitle=collection.subtitle,
        description=collection.description, curator_note=collection.curator_note,
        cover_url=cover_url, wallpaper_count=len(visible), wallpapers=visible,
    )


async def list_public_collections(session: AsyncSession) -> list[CollectionRead]:
    stmt = select(Collection).options(
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.assets),
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.category),
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.rights_records),
    ).where(Collection.is_active.is_(True)).order_by(Collection.sort_order, Collection.title)
    rows = (await session.scalars(stmt)).all()
    return [collection_to_read(row) for row in rows]


async def get_public_collection(session: AsyncSession, slug: str) -> CollectionRead:
    stmt = select(Collection).options(
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.assets),
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.category),
        selectinload(Collection.wallpaper_links).selectinload(CollectionWallpaper.wallpaper).selectinload(Wallpaper.rights_records),
    ).where(Collection.slug == slug, Collection.is_active.is_(True))
    collection = await session.scalar(stmt)
    if collection is None:
        raise APIError(404, "COLLECTION_NOT_FOUND", "The requested collection does not exist.")
    return collection_to_read(collection)
