"""SQLAlchemy model package."""

from app.models.audit_log import AdminAuditLog
from app.models.base import Base
from app.models.category import Category
from app.models.collection import Collection, CollectionWallpaper
from app.models.favorite import Favorite
from app.models.download import WallpaperDownload
from app.models.mfa import UserMfaRecoveryCode
from app.models.newsletter import NewsletterSubscriber
from app.models.rbac import UserPermissionOverride
from app.models.session import UserSession
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_asset import WallpaperAsset
from app.models.wallpaper_rights import WallpaperRights

__all__ = [
    "AdminAuditLog",
    "Base",
    "User",
    "UserSession",
    "Category",
    "Collection",
    "CollectionWallpaper",
    "Favorite",
    "WallpaperDownload",
    "UserMfaRecoveryCode",
    "UserPermissionOverride",
    "NewsletterSubscriber",
    "Wallpaper",
    "WallpaperAsset",
    "WallpaperRights",
]