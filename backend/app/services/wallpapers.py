"""Wallpaper business logic and public discovery queries."""
from math import ceil
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.models.category import Category
from app.models.collection import Collection, CollectionWallpaper
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.schemas.wallpaper import WallpaperCreate, WallpaperListResponse
from app.services.serializers import wallpaper_to_read


async def create_wallpaper(session: AsyncSession, *, payload: WallpaperCreate, current_user: User) -> Wallpaper:
    """Create an unpublished pending wallpaper submission."""
    category = await session.scalar(select(Category).where(Category.id == payload.category_id, Category.is_active.is_(True)))
    if category is None:
        raise APIError(404, "CATEGORY_NOT_FOUND", "The selected category does not exist or is inactive.")
    wallpaper = Wallpaper(
        public_id=f"wall-{uuid4().hex}", title=payload.title, description=payload.description,
        anime_name=payload.anime_name, artist_name=payload.artist_name, category_id=category.id,
        created_by=current_user.id, width=payload.width, height=payload.height,
        aspect_ratio=payload.aspect_ratio, resolution_label=payload.resolution_label,
        orientation=payload.orientation, license_name=payload.license_name,
        license_url=str(payload.license_url) if payload.license_url else None,
        attribution_text=payload.attribution_text, source_url=str(payload.source_url) if payload.source_url else None,
        tags=payload.tags, colors=payload.colors, rights_verified=False, is_active=False,
        is_featured=False, submission_status="pending",
    )
    try:
        session.add(wallpaper)
        await session.flush()
        commit = getattr(session, "commit", None)
        if commit is not None:
            await commit()
        return wallpaper
    except IntegrityError:
        rollback = getattr(session, "rollback", None)
        if rollback is not None:
            await rollback()
        raise APIError(409, "WALLPAPER_CREATION_CONFLICT", "The wallpaper could not be created due to a database conflict.") from None
    except Exception:
        rollback = getattr(session, "rollback", None)
        if rollback is not None:
            await rollback()
        raise


async def list_public_wallpapers(
    session: AsyncSession, *, limit: int = 20, offset: int = 0,
    category_id: UUID | None = None, search: str | None = None,
    category: str | None = None, anime: str | None = None,
    resolution: str | None = None, orientation: str | None = None,
    collection: str | None = None, featured: bool | None = None,
    sort: str = "latest",
) -> WallpaperListResponse:
    """Return published, rights-verified wallpapers with safe whitelisted filters."""
    filters = [Wallpaper.is_active.is_(True), Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None), Category.is_active.is_(True)]
    if category_id is not None:
        filters.append(Wallpaper.category_id == category_id)
    if category:
        filters.append((Category.slug == category.strip().lower()) | (Category.name.ilike(category.strip())))
    if search:
        term = f"%{search.strip()}%"
        filters.append(Wallpaper.title.ilike(term) | Wallpaper.anime_name.ilike(term) | Wallpaper.artist_name.ilike(term) | Wallpaper.description.ilike(term))
    if anime:
        filters.append(Wallpaper.anime_name.ilike(f"%{anime.strip()}%"))
    if resolution:
        filters.append(Wallpaper.resolution_label.ilike(resolution.strip()))
    if orientation:
        filters.append(Wallpaper.orientation == orientation.strip().lower())
    if featured is not None:
        filters.append(Wallpaper.is_featured.is_(featured))

    base = select(Wallpaper).join(Category, Wallpaper.category_id == Category.id).where(*filters)
    count_stmt = select(func.count(func.distinct(Wallpaper.id))).select_from(Wallpaper).join(Category, Wallpaper.category_id == Category.id).where(*filters)
    if collection:
        base = base.join(CollectionWallpaper, CollectionWallpaper.wallpaper_id == Wallpaper.id).join(Collection, Collection.id == CollectionWallpaper.collection_id)
        base = base.where(Collection.slug == collection.strip().lower(), Collection.is_active.is_(True))
        count_stmt = count_stmt.join(CollectionWallpaper, CollectionWallpaper.wallpaper_id == Wallpaper.id).join(Collection, Collection.id == CollectionWallpaper.collection_id).where(Collection.slug == collection.strip().lower(), Collection.is_active.is_(True))

    total = await session.scalar(count_stmt) or 0
    if sort == "latest":
        ordering = (Wallpaper.created_at.desc(),)
    elif sort == "likes":
        ordering = (Wallpaper.favorite_count.desc(), Wallpaper.created_at.desc())
    elif sort == "downloads":
        ordering = (Wallpaper.download_count.desc(), Wallpaper.created_at.desc())
    elif sort in {"popular", "trending"}:
        ordering = ((Wallpaper.download_count + Wallpaper.favorite_count + Wallpaper.view_count).desc(), Wallpaper.is_featured.desc(), Wallpaper.created_at.desc())
    else:
        ordering = (Wallpaper.is_featured.desc(), Wallpaper.created_at.desc())

    statement = base.options(selectinload(Wallpaper.assets), selectinload(Wallpaper.category)).order_by(*ordering).limit(limit).offset(offset)
    result = await session.scalars(statement)
    rows = result.all()
    page = (offset // limit) + 1 if limit else 1
    pages = ceil(total / limit) if limit else 0
    return WallpaperListResponse(
        data=[wallpaper_to_read(row) for row in rows], total=total,
        page=page, page_size=limit, pages=pages,
        has_next=offset + len(rows) < total, has_previous=offset > 0,
    )


async def get_public_wallpaper(session: AsyncSession, *, public_id: str) -> Wallpaper:
    """Return one published and rights-verified wallpaper."""
    statement = select(Wallpaper).join(Category, Wallpaper.category_id == Category.id).options(selectinload(Wallpaper.assets), selectinload(Wallpaper.category)).where(
        Category.is_active.is_(True), Wallpaper.public_id == public_id, Wallpaper.is_active.is_(True),
        Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None),
    )
    wallpaper = await session.scalar(statement)
    if wallpaper is None:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    return wallpaper


async def get_related_wallpapers(session: AsyncSession, wallpaper: Wallpaper, *, limit: int = 8) -> list:
    """Return related published wallpapers from the same category/anime."""
    statement = select(Wallpaper).join(Category, Wallpaper.category_id == Category.id).options(selectinload(Wallpaper.assets), selectinload(Wallpaper.category)).where(
        Category.is_active.is_(True), Wallpaper.id != wallpaper.id, Wallpaper.is_active.is_(True),
        Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None),
        (Wallpaper.category_id == wallpaper.category_id) | (Wallpaper.anime_name == wallpaper.anime_name),
    ).order_by(Wallpaper.is_featured.desc(), Wallpaper.download_count.desc(), Wallpaper.created_at.desc()).limit(limit)
    rows = (await session.scalars(statement)).all()
    return [wallpaper_to_read(row) for row in rows]


async def get_wallpaper_filters(session: AsyncSession) -> dict[str, list[str]]:
    """Get current filter options from published records."""
    common = (Wallpaper.is_active.is_(True), Wallpaper.rights_verified.is_(True), Wallpaper.deleted_at.is_(None))
    anime = (await session.scalars(select(Wallpaper.anime_name).join(Category, Wallpaper.category_id == Category.id).where(*common, Category.is_active.is_(True)).distinct().order_by(Wallpaper.anime_name))).all()
    resolutions = (await session.scalars(select(Wallpaper.resolution_label).join(Category, Wallpaper.category_id == Category.id).where(*common, Category.is_active.is_(True)).distinct().order_by(Wallpaper.resolution_label))).all()
    orientations = (await session.scalars(select(Wallpaper.orientation).join(Category, Wallpaper.category_id == Category.id).where(*common, Category.is_active.is_(True)).distinct().order_by(Wallpaper.orientation))).all()
    return {"anime": list(anime), "resolutions": list(resolutions), "orientations": list(orientations)}
