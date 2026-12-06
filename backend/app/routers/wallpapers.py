"""Public wallpaper discovery, detail, related and download endpoints."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import APIError
from app.core.config import settings
from app.database import get_db
from app.dependencies import get_current_user, get_optional_current_user
from app.models.category import Category
from app.models.download import WallpaperDownload
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_rights import WallpaperRights
from app.schemas.wallpaper import (
    DownloadResponse, WallpaperCreate, WallpaperDetailResponse,
    WallpaperFiltersResponse, WallpaperListResponse, WallpaperRead,
)
from app.services.rate_limit import enforce_download_rate_limit, enforce_view_rate_limit
from app.services.rights import evaluate_wallpaper_rights, public_wallpaper_rights_filters
from app.services.serializers import wallpaper_to_read
from app.services.storage import StorageError, create_signed_image_url
from app.services.wallpapers import (
    create_wallpaper, get_public_wallpaper, get_related_wallpapers,
    get_wallpaper_filters, list_public_wallpapers,
)

router = APIRouter(prefix="/wallpapers", tags=["Wallpapers"])


@router.post("", response_model=WallpaperDetailResponse, status_code=status.HTTP_201_CREATED, summary="Submit a new wallpaper")
async def submit_wallpaper(payload: WallpaperCreate, session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> WallpaperDetailResponse:
    wallpaper = await create_wallpaper(session, payload=payload, current_user=current_user)
    return WallpaperDetailResponse(data=wallpaper_to_read(wallpaper))


@router.get("/filters", response_model=WallpaperFiltersResponse, summary="Get available wallpaper filters")
async def get_filters(session: AsyncSession = Depends(get_db)) -> WallpaperFiltersResponse:
    return WallpaperFiltersResponse(data=await get_wallpaper_filters(session))


@router.get("", response_model=WallpaperListResponse, summary="List published wallpapers")
async def get_wallpapers(
    limit: int | None = Query(default=None, ge=1, le=100),
    offset: int | None = Query(default=None, ge=0),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    category_id: UUID | None = None,
    category: str | None = Query(default=None, max_length=100),
    search: str | None = Query(default=None, min_length=1, max_length=120),
    q: str | None = Query(default=None, min_length=1, max_length=120),
    anime: str | None = Query(default=None, max_length=120),
    resolution: str | None = Query(default=None, max_length=80),
    orientation: Literal["landscape", "portrait", "ultrawide"] | None = None,
    collection: str | None = Query(default=None, max_length=100),
    featured: bool | None = None,
    sort: Literal["popular", "latest", "likes", "downloads", "trending"] = "latest",
    session: AsyncSession = Depends(get_db),
) -> WallpaperListResponse:
    effective_limit = limit or page_size
    effective_offset = offset if offset is not None else (page - 1) * effective_limit
    return await list_public_wallpapers(
        session, limit=effective_limit, offset=effective_offset,
        category_id=category_id, category=category, search=search or q,
        anime=anime, resolution=resolution, orientation=orientation,
        collection=collection, featured=featured, sort=sort,
    )


@router.get("/{public_id}/related", response_model=WallpaperListResponse, summary="Get related wallpapers")
async def get_related(public_id: str, limit: int = Query(default=8, ge=1, le=24), session: AsyncSession = Depends(get_db)) -> WallpaperListResponse:
    wallpaper = await get_public_wallpaper(session, public_id=public_id)
    related = await get_related_wallpapers(session, wallpaper, limit=limit)
    return WallpaperListResponse(data=related, total=len(related), page=1, page_size=limit, pages=1 if related else 0)


@router.post("/{public_id}/downloads", response_model=DownloadResponse, summary="Create a short-lived wallpaper download URL")
async def request_download(
    request: Request,
    public_id: str,
    variant: Literal["original", "2k", "1080p", "mobile"] = Query(default="original"),
    session: AsyncSession = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
) -> DownloadResponse:
    await enforce_download_rate_limit(request, current_user.id if current_user else None)
    stmt = select(Wallpaper).join(Category, Wallpaper.category_id == Category.id).options(
        selectinload(Wallpaper.assets), selectinload(Wallpaper.rights_records)
    ).where(
        Category.is_active.is_(True), Wallpaper.public_id == public_id,
        *public_wallpaper_rights_filters(),
    )
    wallpaper = await session.scalar(stmt)
    if wallpaper is None:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    display_decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="display")
    if not display_decision.allowed:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="download")
    if not decision.allowed:
        raise APIError(403, "DOWNLOAD_NOT_PERMITTED", "The rights record does not permit this download.", {"reasons": list(decision.reasons)})
    asset = next(
        (
            item for item in wallpaper.assets
            if item.variant == variant and item.bucket == settings.supabase_originals_bucket
        ),
        None,
    )
    if asset is None:
        raise APIError(404, "ASSET_VARIANT_NOT_FOUND", f"No {variant} download is available for this wallpaper.")
    try:
        url = await create_signed_image_url(bucket=asset.bucket, object_path=asset.object_path)
    except StorageError:
        raise APIError(503, "STORAGE_UNAVAILABLE", "Download storage is temporarily unavailable.") from None
    session.add(WallpaperDownload(wallpaper_id=wallpaper.id, user_id=current_user.id if current_user else None, variant=variant))
    await session.execute(update(Wallpaper).where(Wallpaper.id == wallpaper.id).values(download_count=Wallpaper.download_count + 1))
    await session.commit()
    return DownloadResponse(data={"download_url": url, "variant": variant, "expires_in": settings.supabase_signed_url_expire_seconds})


@router.post("/{public_id}/views", status_code=202, summary="Record a wallpaper detail view")
async def record_view(request: Request, public_id: str, session: AsyncSession = Depends(get_db)) -> dict[str, object]:
    await enforce_view_rate_limit(request)
    result = await session.execute(
        update(Wallpaper)
        .where(
            Wallpaper.public_id == public_id,
            *public_wallpaper_rights_filters(),
            Wallpaper.category.has(Category.is_active.is_(True)),
        )
        .values(view_count=Wallpaper.view_count + 1)
    )
    if result.rowcount == 0:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    await session.commit()
    return {"data": {"public_id": public_id, "view_recorded": True}}


@router.get("/{public_id}", response_model=WallpaperDetailResponse, summary="Get wallpaper details")
async def get_wallpaper_details(public_id: str, session: AsyncSession = Depends(get_db)) -> WallpaperDetailResponse:
    wallpaper = await get_public_wallpaper(session, public_id=public_id)
    return WallpaperDetailResponse(data=wallpaper_to_read(wallpaper))
