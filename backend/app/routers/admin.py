"""Administrator-only moderation and content management APIs."""
from datetime import datetime, timezone
import hashlib
import logging
from uuid import UUID, uuid4
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import APIError
from app.core.monitoring import capture_operational_error
from app.database import get_db
from app.dependencies import (
    get_current_admin,
    get_current_owner,
    get_current_staff,
    require_permission,
    require_step_up_mfa,
)
from app.models.audit_log import AdminAuditLog
from app.models.category import Category
from app.models.collection import Collection, CollectionWallpaper
from app.models.download import WallpaperDownload
from app.models.newsletter import NewsletterSubscriber
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_asset import WallpaperAsset
from app.models.wallpaper_rights import WallpaperRights
from app.schemas.category import CategoryCreate, CategoryPatch, CategoryRead
from app.schemas.collection import CollectionCreate, CollectionPatch, CollectionWallpaperInput
from app.schemas.auth import MfaResetRequest
from app.schemas.wallpaper import (
    ModerationRequest, RightsRecordCreate, RightsReviewRequest,
    WallpaperCreate, WallpaperPatch, WallpaperRead,
)
from app.services.collections import collection_to_read
from app.services.mfa import reset_user_mfa
from app.services.rights import evaluate_wallpaper_rights, public_wallpaper_rights_filters
from app.services.serializers import wallpaper_to_read
from app.services.image_validation import ImageValidationError, make_sanitized_variants
from app.services.storage import StorageError, delete_image, download_image_bytes, upload_image
from app.core.config import settings
from app.services.permissions import (
    get_effective_permissions_for_user,
    load_user_permission_overrides,
    resolve_effective_permissions,
    serialize_permission_catalog,
    split_permission_overrides,
)
from app.services.rbac import UserRole, apply_user_security_change, update_sub_admin_permissions
from app.services.wallpapers import create_wallpaper

router = APIRouter(prefix="/admin", tags=["Admin"])
PUBLIC_PREVIEW_CACHE_CONTROL = "60"


class AssetInput(BaseModel):
    variant: str = Field(pattern=r"^(thumbnail|preview|original|2k|1080p|mobile)$")
    bucket: str = Field(min_length=1, max_length=80)
    object_path: str = Field(min_length=1, max_length=500)
    width: int = Field(gt=0, le=30000)
    height: int = Field(gt=0, le=30000)
    content_type: str = Field(pattern=r"^image/(jpeg|png|webp)$")
    size_bytes: int = Field(gt=0)
    checksum_sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")

    @model_validator(mode="after")
    def validate_bucket_for_variant(self):
        expected_bucket = (
            settings.supabase_previews_bucket
            if self.variant in {"preview", "thumbnail"}
            else settings.supabase_originals_bucket
        )
        if self.bucket != expected_bucket:
            raise ValueError(f"Variant '{self.variant}' must be stored in bucket '{expected_bucket}'.")
        return self


class AdminWallpaperCreate(WallpaperCreate):
    assets: list[AssetInput] = Field(default_factory=list, max_length=6)


class SubmissionRead(BaseModel):
    wallpaper: WallpaperRead
    submission_status: str
    moderation_notes: str | None = None
    submitted_by: UUID | None = None
    submitted_at: datetime


class SubmissionListResponse(BaseModel):
    data: list[SubmissionRead]
    total: int
    page: int
    page_size: int


class MessageResponse(BaseModel):
    data: dict[str, object]


class AdminUserPatch(BaseModel):
    role: UserRole | None = None
    is_active: bool | None = None
    reason: str | None = Field(default=None, max_length=500)


class AdminUserRead(BaseModel):
    id: UUID
    username: str
    email: str
    role: str
    is_active: bool
    created_at: datetime


class AdminUserListResponse(BaseModel):
    data: list[AdminUserRead]
    total: int
    page: int
    page_size: int


class SubAdminPermissionUpdateRequest(BaseModel):
    allow: list[str] = Field(default_factory=list, max_length=64)
    deny: list[str] = Field(default_factory=list, max_length=64)
    reason: str | None = Field(default=None, max_length=500)


async def _get_wallpaper_for_admin(session: AsyncSession, public_id: str, *, rights: bool = False) -> Wallpaper:
    options = [selectinload(Wallpaper.assets), selectinload(Wallpaper.category)]
    if rights:
        options.append(selectinload(Wallpaper.rights_records))
    wallpaper = await session.scalar(select(Wallpaper).options(*options).where(Wallpaper.public_id == public_id, Wallpaper.deleted_at.is_(None)))
    if wallpaper is None:
        raise APIError(404, "WALLPAPER_NOT_FOUND", "The requested wallpaper does not exist.")
    return wallpaper


def _require_display_rights(wallpaper: Wallpaper) -> None:
    decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="display")
    if not decision.allowed:
        raise APIError(409, "RIGHTS_NOT_VERIFIED", "Wallpaper cannot be published until its public-display permissions are verified.", {"reasons": list(decision.reasons)})


def _require_download_asset_when_permitted(wallpaper: Wallpaper) -> None:
    decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="download")
    if decision.allowed and not any(
        asset.variant == "original" and asset.bucket == settings.supabase_originals_bucket
        for asset in wallpaper.assets
    ):
        raise APIError(409, "DOWNLOAD_ASSET_REQUIRED", "A private original asset is required when download permission is enabled.")


async def _cleanup_uploaded_objects(objects: list[tuple[str, str]], *, reason: str) -> None:
    """Best-effort reverse cleanup of newly uploaded storage objects after failure."""
    log = logging.getLogger(__name__)
    for bucket, path in reversed(objects):
        try:
            await delete_image(object_path=path, bucket=bucket)
        except StorageError:
            log.error(
                "Could not clean up storage object (%s); bucket=%s path=%s",
                reason,
                bucket,
                path,
            )


async def _promote_staged_assets(wallpaper: Wallpaper) -> tuple[str | None, list[tuple[str, str]]]:
    """Promote staged upload into private downloads and public preview assets.

    Returns the old staging path and every newly uploaded object so the caller
    can clean them up if the database transaction fails.
    """
    source = next((asset for asset in wallpaper.assets if asset.variant == "original" and asset.bucket == settings.supabase_submission_bucket), None)
    if source is None:
        has_public_preview = any(
            asset.variant == "preview" and asset.bucket == settings.supabase_previews_bucket
            for asset in wallpaper.assets
        )
        if not has_public_preview:
            raise APIError(409, "PREVIEW_ASSET_REQUIRED", "A public preview asset must be registered before publishing this wallpaper.")
        return None, []

    original_source_path = source.object_path
    source_snapshot = (
        source.bucket,
        source.object_path,
        source.width,
        source.height,
        source.content_type,
        source.size_bytes,
        source.checksum_sha256,
    )
    existing_private = {
        asset.variant for asset in wallpaper.assets
        if asset.bucket == settings.supabase_originals_bucket and asset is not source
    }
    existing_public = {
        asset.variant for asset in wallpaper.assets
        if asset.bucket == settings.supabase_previews_bucket
    }
    private_variants = ("original", "2k", "1080p", "mobile")
    public_variants = ("preview", "thumbnail")
    needed_private = ["original"] + [variant for variant in ("2k", "1080p", "mobile") if variant not in existing_private]
    needed_public = [variant for variant in public_variants if variant not in existing_public]

    try:
        raw = await download_image_bytes(bucket=source.bucket, object_path=source.object_path)
        variants = make_sanitized_variants(
            raw,
            variants=(*needed_private, *needed_public),
            reuse_clean_webp_original=True,
        )
    except StorageError:
        raise APIError(503, "STORAGE_UNAVAILABLE", "Could not read the private staged image.") from None
    except ImageValidationError as exc:
        capture_operational_error(
            "image.processing_failed",
            "Staged image promotion failed during variant generation.",
            severity="error",
            exc=exc,
            context={"public_id": wallpaper.public_id},
        )
        raise APIError(422, "INVALID_STAGED_IMAGE", str(exc)) from None

    base = f"wallpapers/{wallpaper.public_id}"
    preview_rev = f"r-{uuid4().hex[:8]}"
    newly_uploaded: list[tuple[str, str]] = []
    pending_assets: list[WallpaperAsset] = []
    promoted_original_meta: tuple[str, int, int, str, int, str] | None = None

    try:
        for variant in private_variants:
            if variant not in needed_private:
                continue
            content, width, height, content_type = variants[variant]
            checksum = hashlib.sha256(content).hexdigest()
            size_bytes = len(content)
            path = f"{base}/{variant}.webp"
            await upload_image(
                file_bytes=content, object_path=path, content_type=content_type,
                bucket=settings.supabase_originals_bucket,
            )
            newly_uploaded.append((settings.supabase_originals_bucket, path))
            if variant == "original":
                promoted_original_meta = (path, width, height, content_type, size_bytes, checksum)
            else:
                pending_assets.append(WallpaperAsset(
                    variant=variant, bucket=settings.supabase_originals_bucket,
                    object_path=path, width=width, height=height,
                    content_type=content_type, size_bytes=size_bytes,
                    checksum_sha256=checksum,
                ))

        for variant in public_variants:
            if variant not in needed_public:
                continue
            content, width, height, content_type = variants[variant]
            checksum = hashlib.sha256(content).hexdigest()
            size_bytes = len(content)
            path = f"{base}/{preview_rev}/{variant}.webp"
            await upload_image(
                file_bytes=content, object_path=path, content_type=content_type,
                bucket=settings.supabase_previews_bucket,
                cache_control=PUBLIC_PREVIEW_CACHE_CONTROL,
            )
            newly_uploaded.append((settings.supabase_previews_bucket, path))
            pending_assets.append(WallpaperAsset(
                variant=variant, bucket=settings.supabase_previews_bucket,
                object_path=path, width=width, height=height,
                content_type=content_type, size_bytes=size_bytes,
                checksum_sha256=checksum,
            ))
    except Exception as exc:
        (
            source.bucket,
            source.object_path,
            source.width,
            source.height,
            source.content_type,
            source.size_bytes,
            source.checksum_sha256,
        ) = source_snapshot
        await _cleanup_uploaded_objects(newly_uploaded, reason="partial promotion")
        if isinstance(exc, StorageError):
            raise APIError(503, "STORAGE_UNAVAILABLE", "Could not prepare all image variants for publishing.") from None
        raise

    if promoted_original_meta is not None:
        orig_path, orig_w, orig_h, orig_ct, orig_size, orig_sha = promoted_original_meta
        source.bucket = settings.supabase_originals_bucket
        source.object_path = orig_path
        source.width = orig_w
        source.height = orig_h
        source.content_type = orig_ct
        source.size_bytes = orig_size
        source.checksum_sha256 = orig_sha
    wallpaper.assets.extend(pending_assets)

    return original_source_path, newly_uploaded


async def _remove_public_preview_assets(
    session: AsyncSession,
    wallpaper: Wallpaper,
) -> tuple[list[str], list[str]]:
    """Remove public preview/thumbnail objects while preserving private originals for admin retention."""
    removed_variants: list[str] = []
    failed_variants: list[str] = []
    public_assets = [
        asset for asset in list(wallpaper.assets)
        if asset.variant in {"preview", "thumbnail"} or asset.bucket == settings.supabase_previews_bucket
    ]
    for asset in public_assets:
        try:
            await delete_image(object_path=asset.object_path, bucket=asset.bucket)
            await session.delete(asset)
            if asset in wallpaper.assets:
                wallpaper.assets.remove(asset)
            removed_variants.append(asset.variant)
        except StorageError:
            logging.getLogger(__name__).warning(
                "Could not remove revoked public preview object; public_id=%s variant=%s path=%s",
                wallpaper.public_id,
                asset.variant,
                asset.object_path,
            )
            failed_variants.append(asset.variant)
    if failed_variants:
        wallpaper.storage_cleanup_pending = True
    elif not wallpaper.deleted_at:
        wallpaper.storage_cleanup_pending = False
    return removed_variants, failed_variants


async def _remove_staged_submission_assets(
    session: AsyncSession,
    wallpaper: Wallpaper,
) -> tuple[list[str], list[str]]:
    """Remove private staged upload objects in supabase_submission_bucket for rejected submissions."""
    removed_paths: list[str] = []
    failed_paths: list[str] = []
    staged_assets = [
        asset for asset in list(wallpaper.assets)
        if asset.bucket == settings.supabase_submission_bucket
    ]
    for asset in staged_assets:
        try:
            await delete_image(object_path=asset.object_path, bucket=asset.bucket)
            await session.delete(asset)
            if asset in wallpaper.assets:
                wallpaper.assets.remove(asset)
            removed_paths.append(asset.object_path)
        except StorageError:
            logging.getLogger(__name__).warning(
                "Could not remove rejected staged submission object; public_id=%s variant=%s path=%s",
                wallpaper.public_id,
                asset.variant,
                asset.object_path,
            )
            failed_paths.append(asset.object_path)
    return removed_paths, failed_paths


async def _ensure_public_previews_from_original(wallpaper: Wallpaper) -> list[tuple[str, str]]:
    """Regenerate versioned public preview/thumbnail assets from retained private originals if absent."""
    public_variants = {
        asset.variant for asset in wallpaper.assets
        if asset.bucket == settings.supabase_previews_bucket
    }
    needed = [variant for variant in ("preview", "thumbnail") if variant not in public_variants]
    if not needed:
        return []

    original_asset = next(
        (
            asset for asset in wallpaper.assets
            if asset.variant == "original" and asset.bucket == settings.supabase_originals_bucket
        ),
        None,
    )
    if original_asset is None:
        return []

    try:
        raw = await download_image_bytes(bucket=original_asset.bucket, object_path=original_asset.object_path)
        variants = make_sanitized_variants(raw, variants=needed)
    except StorageError:
        raise APIError(503, "STORAGE_UNAVAILABLE", "Could not read private original image to regenerate public previews.") from None
    except ImageValidationError as exc:
        capture_operational_error(
            "image.processing_failed",
            "Public preview regeneration failed.",
            severity="error",
            exc=exc,
            context={"public_id": wallpaper.public_id},
        )
        raise APIError(422, "INVALID_STAGED_IMAGE", str(exc)) from None

    preview_rev = f"r-{uuid4().hex[:8]}"
    newly_uploaded: list[tuple[str, str]] = []
    pending_previews: list[WallpaperAsset] = []
    try:
        for variant in needed:
            content, width, height, content_type = variants[variant]
            checksum = hashlib.sha256(content).hexdigest()
            size_bytes = len(content)
            path = f"wallpapers/{wallpaper.public_id}/{preview_rev}/{variant}.webp"
            await upload_image(
                file_bytes=content,
                object_path=path,
                content_type=content_type,
                bucket=settings.supabase_previews_bucket,
                cache_control=PUBLIC_PREVIEW_CACHE_CONTROL,
            )
            newly_uploaded.append((settings.supabase_previews_bucket, path))
            pending_previews.append(WallpaperAsset(
                variant=variant,
                bucket=settings.supabase_previews_bucket,
                object_path=path,
                width=width,
                height=height,
                content_type=content_type,
                size_bytes=size_bytes,
                checksum_sha256=checksum,
            ))
    except Exception as exc:
        await _cleanup_uploaded_objects(newly_uploaded, reason="preview regeneration")
        if isinstance(exc, StorageError):
            raise APIError(503, "STORAGE_UNAVAILABLE", "Could not upload regenerated public preview assets.") from None
        raise
    wallpaper.assets.extend(pending_previews)
    return newly_uploaded


@router.get("/permissions/registry", response_model=MessageResponse, summary="Inspect RBAC permission registry and effective caller permissions")
async def read_permission_registry(
    request: Request,
    session: AsyncSession = Depends(get_db),
    staff: User = Depends(get_current_staff),
) -> MessageResponse:
    effective = getattr(request.state, "effective_permissions", None)
    if effective is None:
        effective = await get_effective_permissions_for_user(session, staff)
    return MessageResponse(
        data={
            "role": staff.role,
            "dashboard_scope": staff.role,
            "effective_permissions": sorted(effective),
            "registry": serialize_permission_catalog(),
        }
    )


@router.get("/audit-logs", response_model=MessageResponse, summary="List persistent RBAC, MFA, and security audit logs")
async def list_audit_logs(
    action: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("audit:logs.read")),
) -> MessageResponse:
    filters = []
    if action:
        filters.append(AdminAuditLog.action == action.strip())
    total = await session.scalar(select(func.count(AdminAuditLog.id)).where(*filters)) or 0
    rows = (
        await session.scalars(
            select(AdminAuditLog)
            .where(*filters)
            .order_by(AdminAuditLog.created_at.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
    ).all()
    return MessageResponse(
        data={
            "items": [
                {
                    "id": str(row.id),
                    "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
                    "actor_role": row.actor_role,
                    "target_user_id": str(row.target_user_id) if row.target_user_id else None,
                    "action": row.action,
                    "request_id": row.request_id,
                    "before_state": row.before_state,
                    "after_state": row.after_state,
                    "reason": row.reason,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            "total": int(total),
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/users", response_model=AdminUserListResponse, summary="Search and list user accounts")
async def list_admin_users(
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("users:read")),
) -> AdminUserListResponse:
    filters = []
    if search:
        term = f"%{search.strip()}%"
        filters.append((User.username.ilike(term)) | (User.email.ilike(term)))
    total = await session.scalar(select(func.count(User.id)).where(*filters)) or 0
    rows = (await session.scalars(select(User).where(*filters).order_by(User.created_at.desc()).limit(page_size).offset((page - 1) * page_size))).all()
    return AdminUserListResponse(
        data=[AdminUserRead(id=row.id, username=row.username, email=row.email, role=row.role, is_active=row.is_active, created_at=row.created_at) for row in rows],
        total=total, page=page, page_size=page_size,
    )


@router.get("/users/{user_id}/permissions", response_model=MessageResponse, summary="Inspect granular RBAC permissions for a user account")
async def get_user_permissions(
    user_id: UUID,
    session: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission("sub_admins:permissions.manage")),
) -> MessageResponse:
    target = await session.get(User, user_id)
    if target is None:
        raise APIError(404, "USER_NOT_FOUND", "The requested user does not exist.")
    overrides = await load_user_permission_overrides(session, target)
    allow, deny = split_permission_overrides(overrides)
    effective = sorted(resolve_effective_permissions(target.role, overrides))
    return MessageResponse(
        data={
            "user_id": str(target.id),
            "role": target.role,
            "allow": allow,
            "deny": deny,
            "effective_permissions": effective,
            "registry": serialize_permission_catalog(),
        }
    )


@router.put("/users/{user_id}/permissions", response_model=MessageResponse, summary="Owner-only Sub-admin permission grant and denial management")
async def put_sub_admin_permissions(
    request: Request,
    user_id: UUID,
    payload: SubAdminPermissionUpdateRequest,
    session: AsyncSession = Depends(get_db),
    actor: User = Depends(require_permission("sub_admins:permissions.manage")),
    _: User = Depends(require_step_up_mfa),
) -> MessageResponse:
    target = await session.get(User, user_id)
    if target is None:
        raise APIError(404, "USER_NOT_FOUND", "The requested user does not exist.")
    allow, deny, effective, audit_entry = await update_sub_admin_permissions(
        session,
        actor=actor,
        target=target,
        allow=payload.allow,
        deny=payload.deny,
        reason=payload.reason,
        request_id=request.headers.get("X-Request-Id"),
    )
    if audit_entry is not None:
        await session.commit()
    return MessageResponse(
        data={
            "user_id": str(target.id),
            "role": target.role,
            "allow": allow,
            "deny": deny,
            "effective_permissions": effective,
            "sessions_invalidated": audit_entry is not None,
            "token_version": int(target.token_version),
            "audit_log_id": str(audit_entry.id) if audit_entry is not None else None,
        }
    )


@router.patch("/users/{user_id}", response_model=MessageResponse, summary="Change a user role or activation state")
async def update_admin_user(
    request: Request,
    user_id: UUID,
    payload: AdminUserPatch,
    session: AsyncSession = Depends(get_db),
    actor: User = Depends(require_permission("users:status.manage")),
    _: User = Depends(require_step_up_mfa),
) -> MessageResponse:
    user = await session.get(User, user_id)
    if user is None:
        raise APIError(404, "USER_NOT_FOUND", "The requested user does not exist.")
    updates = payload.model_dump(exclude_unset=True)
    reason = updates.pop("reason", None)
    request_id = request.headers.get("X-Request-Id")
    actor_permissions = getattr(request.state, "effective_permissions", None)
    changed_privileges, audit_entry = await apply_user_security_change(
        session,
        actor=actor,
        target=user,
        updates=updates,
        actor_permissions=actor_permissions,
        request_id=request_id,
        reason=reason,
    )
    if changed_privileges:
        await session.commit()
    return MessageResponse(
        data={
            "user_id": str(user_id),
            "role": user.role,
            "is_active": user.is_active,
            "sessions_invalidated": changed_privileges,
            "audit_log_id": str(audit_entry.id) if audit_entry is not None else None,
        }
    )


@router.post("/users/{user_id}/mfa/reset", response_model=MessageResponse, summary="Owner-only recovery reset of a user's MFA")
async def admin_reset_user_mfa(
    request: Request,
    user_id: UUID,
    payload: MfaResetRequest,
    session: AsyncSession = Depends(get_db),
    owner: User = Depends(require_permission("mfa:reset")),
    _: User = Depends(require_step_up_mfa),
) -> MessageResponse:
    target = await session.get(User, user_id)
    if target is None:
        raise APIError(404, "USER_NOT_FOUND", "The requested user does not exist.")
    if target.id == owner.id:
        raise APIError(409, "CANNOT_RESET_OWN_MFA_VIA_API", "Use offline owner recovery CLI or recovery codes for self-recovery.")
    audit_entry = await reset_user_mfa(
        session,
        actor=owner,
        actor_role=str(owner.role),
        target=target,
        reason=payload.reason,
        request_id=request.headers.get("X-Request-Id"),
    )
    await session.commit()
    return MessageResponse(
        data={
            "user_id": str(target.id),
            "mfa_enabled": target.mfa_enabled,
            "sessions_invalidated": True,
            "audit_log_id": str(audit_entry.id),
        }
    )


@router.get("/dashboard", response_model=MessageResponse, summary="Get live admin dashboard metrics")
async def dashboard(session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("dashboard:metrics.read"))) -> MessageResponse:
    total_users = await session.scalar(select(func.count(User.id))) or 0
    total_wallpapers = await session.scalar(select(func.count(Wallpaper.id)).where(Wallpaper.is_active.is_(True), Wallpaper.deleted_at.is_(None))) or 0
    total_downloads = await session.scalar(select(func.count(WallpaperDownload.id))) or 0
    pending_submissions = await session.scalar(select(func.count(Wallpaper.id)).where(Wallpaper.submission_status == "pending", Wallpaper.deleted_at.is_(None))) or 0
    pending_newsletter = await session.scalar(select(func.count(NewsletterSubscriber.id)).where(NewsletterSubscriber.status == "pending")) or 0
    return MessageResponse(data={
        "total_users": int(total_users), "total_wallpapers": int(total_wallpapers),
        "total_downloads": int(total_downloads), "pending_submissions": int(pending_submissions),
        "pending_newsletter_requests": int(pending_newsletter),
    })


@router.get("/submissions", response_model=SubmissionListResponse, summary="List wallpaper submissions")
async def list_submissions(
    submission_status: str = Query(default="pending", pattern=r"^(pending|approved|rejected|all)$"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("submissions:read")),
) -> SubmissionListResponse:
    filters = [Wallpaper.deleted_at.is_(None)]
    if submission_status != "all":
        filters.append(Wallpaper.submission_status == submission_status)
    total = await session.scalar(select(func.count(Wallpaper.id)).where(*filters)) or 0
    stmt = select(Wallpaper).options(selectinload(Wallpaper.assets), selectinload(Wallpaper.category)).where(*filters).order_by(Wallpaper.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    rows = (await session.scalars(stmt)).all()
    data = [SubmissionRead(
        wallpaper=wallpaper_to_read(row), submission_status=row.submission_status,
        moderation_notes=row.moderation_notes, submitted_by=row.created_by,
        submitted_at=row.created_at,
    ) for row in rows]
    return SubmissionListResponse(data=data, total=total, page=page, page_size=page_size)


@router.patch("/submissions/{public_id}", response_model=MessageResponse, summary="Approve or reject a wallpaper submission")
async def moderate_submission(
    public_id: str, payload: ModerationRequest,
    session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("submissions:moderate")),
) -> MessageResponse:
    wallpaper = await _get_wallpaper_for_admin(session, public_id, rights=True)
    if wallpaper.submission_status != "pending":
        raise APIError(409, "SUBMISSION_ALREADY_REVIEWED", "This submission is no longer pending.")
    old_staging_path = None
    promoted_objects: list[tuple[str, str]] = []
    if payload.action == "approve":
        _require_display_rights(wallpaper)
        old_staging_path, promoted_objects = await _promote_staged_assets(wallpaper)
    try:
        moderated_at = datetime.now(timezone.utc)
        if payload.action == "approve":
            _require_download_asset_when_permitted(wallpaper)
            wallpaper.rights_verified = True
            wallpaper.is_active = True
            wallpaper.submission_status = "approved"
        else:
            wallpaper.rights_verified = False
            wallpaper.is_active = False
            wallpaper.is_featured = False
            wallpaper.submission_status = "rejected"
            for record in wallpaper.rights_records:
                if record.status == "pending":
                    record.status = "rejected"
                    record.reviewed_by = admin.id
                    record.reviewed_at = moderated_at
                    if payload.reviewer_note and not getattr(record, "review_notes", None):
                        record.review_notes = payload.reviewer_note
        wallpaper.moderated_by = admin.id
        wallpaper.moderated_at = moderated_at
        wallpaper.moderation_notes = payload.reviewer_note
        await session.commit()
    except Exception:
        await session.rollback()
        await _cleanup_uploaded_objects(promoted_objects, reason="failed moderation transaction")
        raise

    removed_staged: list[str] = []
    if payload.action == "approve" and old_staging_path:
        try:
            await delete_image(object_path=old_staging_path, bucket=settings.supabase_submission_bucket)
        except StorageError:
            logging.getLogger(__name__).warning(
                "Could not remove old staging object after approval; public_id=%s",
                public_id,
            )
    elif payload.action == "reject":
        removed_staged, failed_staged = await _remove_staged_submission_assets(session, wallpaper)
        if removed_staged or failed_staged:
            wallpaper.storage_cleanup_pending = bool(failed_staged)
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                logging.getLogger(__name__).warning(
                    "Could not persist staged asset cleanup metadata after rejection; public_id=%s",
                    public_id,
                )
    return MessageResponse(
        data={
            "public_id": public_id,
            "submission_status": wallpaper.submission_status,
            "staged_assets_removed": len(removed_staged),
            "storage_cleanup_pending": bool(getattr(wallpaper, "storage_cleanup_pending", False)),
        }
    )


@router.post("/wallpapers", response_model=MessageResponse, status_code=201, summary="Create a curated wallpaper record")
async def create_admin_wallpaper(
    payload: AdminWallpaperCreate, session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("wallpapers:create")),
) -> MessageResponse:
    wallpaper_payload = WallpaperCreate.model_validate(payload.model_dump(exclude={"assets"}))
    wallpaper = await create_wallpaper(session, payload=wallpaper_payload, current_user=admin)
    try:
        for asset in payload.assets:
            session.add(WallpaperAsset(wallpaper_id=wallpaper.id, **asset.model_dump()))
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise APIError(409, "ASSET_CONFLICT", "One or more asset variants already exist or have invalid storage metadata.") from None
    return MessageResponse(data={"public_id": wallpaper.public_id, "submission_status": wallpaper.submission_status, "assets_registered": len(payload.assets)})


@router.patch("/wallpapers/{public_id}", response_model=MessageResponse, summary="Update wallpaper metadata or publication state")
async def patch_admin_wallpaper(
    public_id: str, payload: WallpaperPatch,
    session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("wallpapers:edit")),
) -> MessageResponse:
    wallpaper = await _get_wallpaper_for_admin(session, public_id, rights=True)
    changes = payload.model_dump(exclude_unset=True)
    requested_publish = changes.pop("is_active", None)
    for key, value in changes.items():
        if key in {"license_url", "source_url"} and value is not None:
            value = str(value)
        if value is not None or key in {"description", "artist_name", "license_url", "attribution_text", "source_url"}:
            setattr(wallpaper, key, value)
    if requested_publish is True:
        _require_display_rights(wallpaper)
        newly_uploaded_previews = await _ensure_public_previews_from_original(wallpaper)
        public_variants = {
            asset.variant for asset in wallpaper.assets
            if asset.bucket == settings.supabase_previews_bucket
        }
        if "preview" not in public_variants:
            raise APIError(409, "PREVIEW_ASSET_REQUIRED", "Register a public preview asset before publishing this wallpaper.")
        _require_download_asset_when_permitted(wallpaper)
        wallpaper.is_active = True
        wallpaper.rights_verified = True
        wallpaper.submission_status = "approved"
        wallpaper.moderated_by = admin.id
        wallpaper.moderated_at = datetime.now(timezone.utc)
    elif requested_publish is False:
        newly_uploaded_previews = []
        wallpaper.is_active = False
        wallpaper.is_featured = False
    else:
        newly_uploaded_previews = []
    if wallpaper.is_featured and not wallpaper.is_active:
        raise APIError(409, "FEATURED_WALLPAPER_MUST_BE_PUBLISHED", "Only published wallpapers can be featured.")
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        for bucket, path in reversed(newly_uploaded_previews):
            try:
                await delete_image(object_path=path, bucket=bucket)
            except StorageError:
                pass
        raise
    return MessageResponse(data={"public_id": public_id, "updated": True, "is_active": wallpaper.is_active})


@router.delete("/wallpapers/{public_id}", response_model=MessageResponse, summary="Soft-delete a wallpaper")
async def delete_admin_wallpaper(public_id: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("wallpapers:delete"))) -> MessageResponse:
    wallpaper = await _get_wallpaper_for_admin(session, public_id)
    wallpaper.is_active = False
    wallpaper.is_featured = False
    wallpaper.deleted_at = datetime.now(timezone.utc)
    wallpaper.storage_cleanup_pending = True
    await session.commit()
    return MessageResponse(data={"public_id": public_id, "deleted": True, "storage_cleanup_pending": True})


@router.post("/wallpapers/{public_id}/cleanup-storage", response_model=MessageResponse, summary="Retry storage cleanup for a soft-deleted or revoked wallpaper")
async def cleanup_deleted_wallpaper_storage(public_id: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("wallpapers:storage.cleanup"))) -> MessageResponse:
    wallpaper = await session.scalar(
        select(Wallpaper)
        .options(selectinload(Wallpaper.assets))
        .where(
            Wallpaper.public_id == public_id,
            (Wallpaper.deleted_at.is_not(None)) | (Wallpaper.storage_cleanup_pending.is_(True)),
        )
    )
    if wallpaper is None:
        raise APIError(404, "DELETED_WALLPAPER_NOT_FOUND", "The deleted wallpaper does not exist.")
    if wallpaper.deleted_at is not None:
        failures = []
        for asset in list(wallpaper.assets):
            try:
                await delete_image(object_path=asset.object_path, bucket=asset.bucket)
                await session.delete(asset)
            except StorageError:
                failures.append(asset.variant)
        wallpaper.storage_cleanup_pending = bool(failures)
    else:
        _, failures = await _remove_public_preview_assets(session, wallpaper)
        if wallpaper.submission_status == "rejected":
            _, staged_failures = await _remove_staged_submission_assets(session, wallpaper)
            failures.extend(staged_failures)
            wallpaper.storage_cleanup_pending = bool(failures)
    await session.commit()
    if failures:
        raise APIError(503, "STORAGE_CLEANUP_INCOMPLETE", "Some storage objects could not be deleted; cleanup remains pending.", {"failed_variants": failures})
    return MessageResponse(data={"public_id": public_id, "storage_cleanup_pending": False, "removed": True})


@router.post("/wallpapers/{public_id}/rights", response_model=MessageResponse, status_code=201, summary="Attach a rights record for admin review")
async def add_rights_record(public_id: str, payload: RightsRecordCreate, session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("rights:manage"))) -> MessageResponse:
    wallpaper = await _get_wallpaper_for_admin(session, public_id)
    record = WallpaperRights(
        wallpaper_id=wallpaper.id, rights_type=payload.rights_type,
        rights_holder_name=payload.rights_holder_name, license_name=payload.license_name,
        license_url=str(payload.license_url) if payload.license_url else None,
        source_url=str(payload.source_url) if payload.source_url else None,
        permission_evidence_path=payload.permission_evidence_path,
        public_display_allowed=payload.public_display_allowed,
        commercial_use_allowed=payload.commercial_use_allowed,
        downloads_allowed=payload.downloads_allowed,
        modifications_allowed=payload.modifications_allowed,
        attribution_required=payload.attribution_required, required_credit=payload.required_credit,
        territory_scope=payload.territory_scope, territory_details=payload.territory_details,
        granted_at=payload.granted_at, expires_at=payload.expires_at,
        status="pending", submitted_by=admin.id,
    )
    session.add(record)
    await session.commit()
    return MessageResponse(data={"rights_record_id": str(record.id), "status": record.status})


@router.get("/wallpapers/{public_id}/rights", response_model=MessageResponse, summary="Inspect rights and licensing records for a wallpaper")
async def list_wallpaper_rights(public_id: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("wallpapers:rights.read"))) -> MessageResponse:
    wallpaper = await _get_wallpaper_for_admin(session, public_id, rights=True)
    records = []
    for record in wallpaper.rights_records:
        records.append({
            "id": str(record.id), "rights_type": record.rights_type,
            "rights_holder_name": record.rights_holder_name, "license_name": record.license_name,
            "license_url": record.license_url, "source_url": record.source_url,
            "has_permission_evidence": bool(record.permission_evidence_path),
            "public_display_allowed": record.public_display_allowed,
            "commercial_use_allowed": record.commercial_use_allowed,
            "downloads_allowed": record.downloads_allowed,
            "modifications_allowed": record.modifications_allowed,
            "attribution_required": record.attribution_required,
            "required_credit": record.required_credit,
            "territory_scope": record.territory_scope,
            "territory_details": record.territory_details,
            "granted_at": record.granted_at.isoformat() if record.granted_at else None,
            "expires_at": record.expires_at.isoformat() if record.expires_at else None,
            "status": record.status, "review_notes": record.review_notes,
            "reviewed_at": record.reviewed_at.isoformat() if record.reviewed_at else None,
        })
    return MessageResponse(data={"public_id": public_id, "rights_records": records})


@router.patch("/rights/{rights_id}/review", response_model=MessageResponse, summary="Review a rights record")
async def review_rights_record(rights_id: UUID, payload: RightsReviewRequest, session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("rights:manage"))) -> MessageResponse:
    record = await session.get(WallpaperRights, rights_id)
    if record is None:
        raise APIError(404, "RIGHTS_RECORD_NOT_FOUND", "The requested rights record does not exist.")
    updates = payload.model_dump(exclude_unset=True, exclude={"status", "review_notes"})
    for key, value in updates.items():
        if value is not None or key in {"required_credit", "territory_details"}:
            setattr(record, key, value)
    record.status = payload.status
    record.review_notes = payload.review_notes
    record.reviewed_by = admin.id
    record.reviewed_at = datetime.now(timezone.utc)
    await session.flush()

    wallpaper = await session.scalar(
        select(Wallpaper)
        .options(selectinload(Wallpaper.assets), selectinload(Wallpaper.rights_records))
        .where(Wallpaper.id == record.wallpaper_id)
    )
    removed_previews: list[str] = []
    failed_previews: list[str] = []
    if wallpaper is not None:
        display_decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="display")
        if not display_decision.allowed:
            wallpaper.rights_verified = False
            wallpaper.is_active = False
            wallpaper.is_featured = False
            if payload.status == "rejected" and wallpaper.submission_status == "pending":
                wallpaper.submission_status = "rejected"
            wallpaper.moderated_by = admin.id
            wallpaper.moderated_at = datetime.now(timezone.utc)
            removed_previews, failed_previews = await _remove_public_preview_assets(session, wallpaper)

    await session.commit()
    return MessageResponse(data={
        "rights_record_id": str(rights_id),
        "status": record.status,
        "wallpaper_public_id": wallpaper.public_id if wallpaper else None,
        "wallpaper_active": wallpaper.is_active if wallpaper else None,
        "rights_verified": wallpaper.rights_verified if wallpaper else None,
        "public_previews_removed": removed_previews,
        "failed_preview_removals": failed_previews,
        "storage_cleanup_pending": wallpaper.storage_cleanup_pending if wallpaper else False,
    })


@router.post("/rights/cleanup-expired", response_model=MessageResponse, summary="Deactivate expired wallpapers and remove their public previews")
async def cleanup_expired_rights_wallpapers(session: AsyncSession = Depends(get_db), admin: User = Depends(require_permission("rights:manage"))) -> MessageResponse:
    stmt = (
        select(Wallpaper)
        .options(selectinload(Wallpaper.assets), selectinload(Wallpaper.rights_records))
        .where(
            Wallpaper.deleted_at.is_(None),
            (Wallpaper.is_active.is_(True)) | (Wallpaper.rights_verified.is_(True)),
        )
    )
    candidates = (await session.scalars(stmt)).all()
    deactivated: list[str] = []
    previews_removed_total = 0
    cleanup_failures: list[str] = []
    for wallpaper in candidates:
        decision = evaluate_wallpaper_rights(wallpaper.rights_records, {"artwork"}, purpose="display")
        if not decision.allowed:
            wallpaper.rights_verified = False
            wallpaper.is_active = False
            wallpaper.is_featured = False
            wallpaper.moderated_by = admin.id
            wallpaper.moderated_at = datetime.now(timezone.utc)
            removed, failed = await _remove_public_preview_assets(session, wallpaper)
            previews_removed_total += len(removed)
            if failed:
                cleanup_failures.append(wallpaper.public_id)
            deactivated.append(wallpaper.public_id)
    await session.commit()
    return MessageResponse(data={
        "deactivated_count": len(deactivated),
        "deactivated_public_ids": deactivated,
        "previews_removed_count": previews_removed_total,
        "cleanup_pending_public_ids": cleanup_failures,
    })


@router.post("/categories", response_model=MessageResponse, status_code=201)
async def create_category(payload: CategoryCreate, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("categories:manage"))) -> MessageResponse:
    category = Category(**payload.model_dump())
    session.add(category)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise APIError(409, "CATEGORY_CONFLICT", "A category with this slug already exists.") from None
    return MessageResponse(data={"id": str(category.id), "slug": category.slug})


@router.patch("/categories/{slug}", response_model=MessageResponse)
async def patch_category(slug: str, payload: CategoryPatch, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("categories:manage"))) -> MessageResponse:
    category = await session.scalar(select(Category).where(Category.slug == slug))
    if category is None:
        raise APIError(404, "CATEGORY_NOT_FOUND", "The requested category does not exist.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None or key in {"kanji", "romaji", "description", "cover_path", "accent_color"}:
            setattr(category, key, value)
    await session.commit()
    return MessageResponse(data={"slug": slug, "updated": True})


@router.delete("/categories/{slug}", response_model=MessageResponse)
async def deactivate_category(slug: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("categories:manage"))) -> MessageResponse:
    category = await session.scalar(select(Category).where(Category.slug == slug))
    if category is None:
        raise APIError(404, "CATEGORY_NOT_FOUND", "The requested category does not exist.")
    category.is_active = False
    await session.commit()
    return MessageResponse(data={"slug": slug, "active": False, "soft_deleted": True})


@router.post("/collections", response_model=MessageResponse, status_code=201)
async def create_collection(payload: CollectionCreate, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("collections:manage"))) -> MessageResponse:
    collection = Collection(**payload.model_dump())
    session.add(collection)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise APIError(409, "COLLECTION_CONFLICT", "A collection with this slug already exists.") from None
    return MessageResponse(data={"id": str(collection.id), "slug": collection.slug})


@router.patch("/collections/{slug}", response_model=MessageResponse)
async def patch_collection(slug: str, payload: CollectionPatch, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("collections:manage"))) -> MessageResponse:
    collection = await session.scalar(select(Collection).where(Collection.slug == slug))
    if collection is None:
        raise APIError(404, "COLLECTION_NOT_FOUND", "The requested collection does not exist.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(collection, key, value)
    await session.commit()
    return MessageResponse(data={"slug": slug, "updated": True})


@router.delete("/collections/{slug}", response_model=MessageResponse)
async def deactivate_collection(slug: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("collections:manage"))) -> MessageResponse:
    collection = await session.scalar(select(Collection).where(Collection.slug == slug))
    if collection is None:
        raise APIError(404, "COLLECTION_NOT_FOUND", "The requested collection does not exist.")
    collection.is_active = False
    await session.commit()
    return MessageResponse(data={"slug": slug, "active": False})


@router.post("/collections/{slug}/wallpapers", response_model=MessageResponse, status_code=201)
async def add_collection_wallpaper(slug: str, payload: CollectionWallpaperInput, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("collections:manage"))) -> MessageResponse:
    collection = await session.scalar(select(Collection).where(Collection.slug == slug))
    wallpaper = await session.scalar(select(Wallpaper).where(
        Wallpaper.public_id == payload.wallpaper_public_id, *public_wallpaper_rights_filters(),
    ))
    if collection is None or wallpaper is None:
        raise APIError(404, "COLLECTION_OR_WALLPAPER_NOT_FOUND", "The collection or published wallpaper does not exist.")
    existing = await session.scalar(select(CollectionWallpaper.id).where(CollectionWallpaper.collection_id == collection.id, CollectionWallpaper.wallpaper_id == wallpaper.id))
    if existing is None:
        session.add(CollectionWallpaper(collection_id=collection.id, wallpaper_id=wallpaper.id, sort_order=payload.sort_order))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
    return MessageResponse(data={"collection": slug, "wallpaper": payload.wallpaper_public_id, "added": True})


@router.delete("/collections/{slug}/wallpapers/{public_id}", response_model=MessageResponse)
async def remove_collection_wallpaper(slug: str, public_id: str, session: AsyncSession = Depends(get_db), _: User = Depends(require_permission("collections:manage"))) -> MessageResponse:
    stmt = select(CollectionWallpaper).join(Collection).join(Wallpaper).where(Collection.slug == slug, Wallpaper.public_id == public_id)
    link = await session.scalar(stmt)
    if link is None:
        raise APIError(404, "COLLECTION_WALLPAPER_NOT_FOUND", "The wallpaper is not in this collection.")
    await session.delete(link)
    await session.commit()
    return MessageResponse(data={"collection": slug, "wallpaper": public_id, "removed": True})
