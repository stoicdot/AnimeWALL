"""Safe response serializers for ORM objects and storage-backed image URLs."""
from app.core.config import settings
from app.models.wallpaper import Wallpaper
from app.schemas.wallpaper import WallpaperAssetRead, WallpaperRead
from app.services.storage import get_public_image_url
from sqlalchemy import inspect
from sqlalchemy.exc import NoInspectionAvailable


def wallpaper_to_read(wallpaper: Wallpaper) -> WallpaperRead:
    """Convert a wallpaper and its eagerly-loaded assets to API fields."""
    try:
        state = inspect(wallpaper)
    except NoInspectionAvailable:
        category = getattr(wallpaper, "category", None)
        raw_assets = list(getattr(wallpaper, "assets", []) or [])
    else:
        category = None if "category" in state.unloaded else wallpaper.category
        raw_assets = [] if "assets" in state.unloaded else list(wallpaper.assets or [])
    assets: list[WallpaperAssetRead] = []
    for asset in raw_assets:
        is_public_variant = asset.variant in {"preview", "thumbnail"} and asset.bucket == settings.supabase_previews_bucket
        url = get_public_image_url(bucket=asset.bucket, object_path=asset.object_path) if is_public_variant else None
        assets.append(WallpaperAssetRead(
            variant=asset.variant,
            url=url,
            width=asset.width,
            height=asset.height,
            content_type=asset.content_type,
            size_bytes=asset.size_bytes,
        ))
    asset_by_variant = {asset.variant: asset for asset in assets}
    best_image = asset_by_variant.get("preview") or asset_by_variant.get("original") or asset_by_variant.get("2k") or asset_by_variant.get("1080p")
    thumb = asset_by_variant.get("thumbnail") or best_image
    preview = asset_by_variant.get("preview") or best_image
    return WallpaperRead(
        id=wallpaper.id,
        public_id=wallpaper.public_id,
        title=wallpaper.title,
        description=wallpaper.description,
        anime_name=wallpaper.anime_name,
        artist_name=wallpaper.artist_name,
        category_id=wallpaper.category_id,
        category_name=getattr(category, "name", None),
        category_slug=getattr(category, "slug", None),
        width=wallpaper.width,
        height=wallpaper.height,
        aspect_ratio=wallpaper.aspect_ratio,
        resolution_label=wallpaper.resolution_label,
        orientation=wallpaper.orientation,
        license_name=wallpaper.license_name,
        license_url=wallpaper.license_url,
        attribution_text=wallpaper.attribution_text,
        source_url=wallpaper.source_url,
        is_featured=wallpaper.is_featured,
        download_count=wallpaper.download_count,
        favorite_count=wallpaper.favorite_count,
        view_count=wallpaper.view_count,
        tags=wallpaper.tags or [],
        colors=wallpaper.colors or [],
        created_at=getattr(wallpaper, "created_at", None),
        image_url=best_image.url if best_image else None,
        thumbnail_url=thumb.url if thumb else None,
        preview_url=preview.url if preview else None,
        assets=assets,
        anime=wallpaper.anime_name,
        artist=wallpaper.artist_name,
        category=getattr(category, "name", None),
        image=best_image.url if best_image else None,
        thumb=thumb.url if thumb else None,
        likes=wallpaper.favorite_count,
        downloads=wallpaper.download_count,
        views=wallpaper.view_count,
    )
