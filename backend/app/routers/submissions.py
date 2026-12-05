"""User wallpaper submission endpoints with private staging uploads."""
import hashlib
import logging
from datetime import datetime, timezone
from math import gcd
from uuid import uuid4
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.exceptions import APIError
from app.core.monitoring import capture_operational_error
from app.database import get_db
from app.dependencies import get_current_user
from app.models.category import Category
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_asset import WallpaperAsset
from app.models.wallpaper_rights import WallpaperRights
from app.schemas.wallpaper import WallpaperCreate
from app.services.image_validation import ImageValidationError, make_sanitized_original, validate_image
from app.services.rate_limit import enforce_submission_rate_limit
from app.services.serializers import wallpaper_to_read
from app.services.storage import StorageError, delete_image, upload_image

router = APIRouter(prefix="/submissions", tags=["Submissions"])


def _form_bool(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_datetime(value: object, *, field_label: str = "Grant date") -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise APIError(422, "INVALID_GRANT_DATE", f"{field_label} must be a valid ISO date/time.") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise APIError(422, "INVALID_GRANT_DATE", f"{field_label} must include a timezone.")
    return parsed


@router.post(
    "", status_code=201, summary="Submit a wallpaper with a private image upload",
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {"type": "object", "required": ["file", "title", "anime_name", "license_name"], "properties": {
        "file": {"type": "string", "format": "binary"}, "title": {"type": "string"}, "category_id": {"type": "string", "format": "uuid"}, "description": {"type": "string"},
        "anime_name": {"type": "string"}, "artist_name": {"type": "string"}, "category_slug": {"type": "string"},
        "license_name": {"type": "string"}, "license_url": {"type": "string", "format": "uri"}, "source_url": {"type": "string", "format": "uri"},
        "rights_holder_name": {"type": "string"}, "public_display_allowed": {"type": "boolean"}, "downloads_allowed": {"type": "boolean"}, "commercial_use_allowed": {"type": "boolean"}, "modifications_allowed": {"type": "boolean"}, "attribution_required": {"type": "boolean"}, "required_credit": {"type": "string"}, "territory_details": {"type": "string"},
        "territory_scope": {"type": "string", "enum": ["worldwide", "restricted", "unknown"]}, "granted_at": {"type": "string", "format": "date-time"},
        "expires_at": {"type": "string", "format": "date-time"}, "evidence_summary": {"type": "string"},
        "tags": {"type": "string", "description": "Comma-separated tags"}
    }}}}}},
)
async def create_submission(request: Request, session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> dict[str, object]:
    """Accept multipart form metadata + image; store the original privately for moderation."""
    await enforce_submission_rate_limit(request, current_user.id)
    try:
        form = await request.form()
    except Exception:
        raise APIError(400, "INVALID_MULTIPART_FORM", "Request must be a valid multipart form.") from None

    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise APIError(422, "IMAGE_REQUIRED", "An image file is required in the 'file' field.")
    content_type = str(getattr(upload, "content_type", "") or "").lower()
    file_bytes = await upload.read(15 * 1024 * 1024 + 1)
    if len(file_bytes) > 15 * 1024 * 1024:
        raise APIError(413, "IMAGE_TOO_LARGE", "Image size exceeds the 15 MB limit.")
    try:
        validate_image(file_bytes, content_type)
        original_bytes, width, height, original_type = make_sanitized_original(file_bytes)
    except ImageValidationError as exc:
        capture_operational_error(
            "image.processing_failed",
            "Submission image validation or re-encoding failed.",
            severity="warning",
            exc=exc,
            context={"content_type": content_type, "byte_length": len(file_bytes)},
        )
        raise APIError(422, "INVALID_IMAGE", str(exc)) from None

    category_slug = str(form.get("category_slug", "")).strip().lower()
    category_id = str(form.get("category_id", "")).strip()
    if category_slug:
        category = await session.scalar(select(Category).where(Category.slug == category_slug, Category.is_active.is_(True)))
    elif category_id:
        from uuid import UUID
        try:
            category = await session.scalar(select(Category).where(Category.id == UUID(category_id), Category.is_active.is_(True)))
        except ValueError:
            category = None
    else:
        category = None
    if category is None:
        raise APIError(404, "CATEGORY_NOT_FOUND", "A valid active category_slug or category_id is required.")

    divisor = gcd(width, height)
    aspect_ratio = f"{width // divisor}:{height // divisor}"
    orientation = "ultrawide" if width / height > 2.1 else ("landscape" if width >= height else "portrait")
    resolution_label = f"{width}x{height}"
    from pydantic import ValidationError
    try:
        metadata_payload = WallpaperCreate.model_validate({
            "title": str(form.get("title", "")).strip(),
            "description": str(form.get("description", "")).strip() or None,
            "anime_name": str(form.get("anime_name", "")).strip(),
            "artist_name": str(form.get("artist_name", "")).strip() or None,
            "category_id": category.id,
            "width": width, "height": height, "aspect_ratio": aspect_ratio,
            "resolution_label": resolution_label, "orientation": orientation,
            "license_name": str(form.get("license_name", "")).strip(),
            "license_url": str(form.get("license_url", "")).strip() or None,
            "attribution_text": str(form.get("attribution_text", "")).strip() or None,
            "source_url": str(form.get("source_url", "")).strip() or None,
            "tags": [tag.strip() for tag in str(form.get("tags", "")).split(",") if tag.strip()][:30],
            "colors": [],
        })
    except ValidationError as exc:
        details = [{"field": ".".join(str(part) for part in item.get("loc", ())), "message": item.get("msg", "Invalid value.")} for item in exc.errors()]
        raise APIError(422, "INVALID_SUBMISSION_METADATA", "One or more submission fields are invalid.", details) from None
    title = metadata_payload.title
    anime_name = metadata_payload.anime_name
    license_name = metadata_payload.license_name
    artist_name = metadata_payload.artist_name
    rights_holder = str(form.get("rights_holder_name", "")).strip() or artist_name or current_user.username
    if len(rights_holder) > 200:
        raise APIError(422, "INVALID_RIGHTS_HOLDER", "Rights holder name must be 200 characters or fewer.")
    territory_scope = str(form.get("territory_scope", "unknown")).strip().lower()
    if territory_scope not in {"worldwide", "restricted", "unknown"}:
        raise APIError(422, "INVALID_TERRITORY_SCOPE", "territory_scope must be worldwide, restricted or unknown.")
    granted_at = _parse_datetime(form.get("granted_at"), field_label="Grant date")
    expires_at = _parse_datetime(form.get("expires_at"), field_label="Expiry date")
    if granted_at and expires_at and expires_at <= granted_at:
        raise APIError(422, "INVALID_EXPIRY_DATE", "Expiry date must be later than grant date.")
    evidence_summary = str(form.get("evidence_summary", "")).strip()[:2000] or None
    public_display_allowed = _form_bool(form.get("public_display_allowed"))
    downloads_allowed = _form_bool(form.get("downloads_allowed"))
    commercial_use_allowed = _form_bool(form.get("commercial_use_allowed"))
    modifications_allowed = _form_bool(form.get("modifications_allowed"))
    attribution_required = _form_bool(form.get("attribution_required", "true"))
    required_credit = str(form.get("required_credit", "")).strip() or metadata_payload.attribution_text
    effective_attribution_text = metadata_payload.attribution_text or required_credit
    territory_details = str(form.get("territory_details", "")).strip() or None
    public_id = f"wall-{uuid4().hex}"
    object_path = f"{current_user.id}/{public_id}/original.webp"
    original_width, original_height = width, height

    try:
        await upload_image(
            file_bytes=original_bytes, object_path=object_path,
            content_type=original_type, bucket=settings.supabase_submission_bucket,
        )
    except StorageError:
        raise APIError(503, "STORAGE_UNAVAILABLE", "Image upload storage is not configured or is temporarily unavailable.") from None

    wallpaper = Wallpaper(
        id=uuid4(),
        public_id=public_id,
        title=title,
        description=metadata_payload.description,
        anime_name=anime_name, artist_name=artist_name, category_id=category.id,
        created_by=current_user.id, width=width, height=height,
        aspect_ratio=aspect_ratio, resolution_label=resolution_label,
        orientation=orientation, license_name=license_name,
        license_url=str(metadata_payload.license_url) if metadata_payload.license_url else None,
        attribution_text=effective_attribution_text,
        source_url=str(metadata_payload.source_url) if metadata_payload.source_url else None,
        tags=metadata_payload.tags, colors=metadata_payload.colors, rights_verified=False, is_active=False,
        submission_status="pending",
    )
    session.add(wallpaper)
    session.add(WallpaperAsset(
        wallpaper_id=wallpaper.id, variant="original", bucket=settings.supabase_submission_bucket,
        object_path=object_path, width=original_width, height=original_height,
        content_type=original_type, size_bytes=len(original_bytes), checksum_sha256=hashlib.sha256(original_bytes).hexdigest(),
    ))
    session.add(WallpaperRights(
        wallpaper_id=wallpaper.id, rights_type="artwork", rights_holder_name=rights_holder,
        license_name=license_name, license_url=str(metadata_payload.license_url) if metadata_payload.license_url else None,
        source_url=str(metadata_payload.source_url) if metadata_payload.source_url else None,
        public_display_allowed=public_display_allowed,
        downloads_allowed=downloads_allowed,
        commercial_use_allowed=commercial_use_allowed,
        modifications_allowed=modifications_allowed,
        attribution_required=attribution_required,
        required_credit=required_credit,
        territory_scope=territory_scope,
        territory_details=territory_details,
        evidence_summary=evidence_summary,
        granted_at=granted_at,
        expires_at=expires_at,
        status="pending", submitted_by=current_user.id,
    ))
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        try:
            await delete_image(object_path=object_path, bucket=settings.supabase_submission_bucket)
        except StorageError:
            logging.getLogger(__name__).error(
                "Could not remove staged upload after a failed submission transaction; path=%s",
                object_path,
            )
        raise

    return {"data": {"public_id": public_id, "submission_status": "pending", "message": "Submission received for rights and content review."}}


@router.get("/me", summary="List my wallpaper submissions")
async def list_my_submissions(session: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)) -> dict[str, object]:
    rows = (await session.scalars(
        select(Wallpaper)
        .options(
            selectinload(Wallpaper.assets),
            selectinload(Wallpaper.category),
            selectinload(Wallpaper.rights_records),
        )
        .where(Wallpaper.created_by == current_user.id, Wallpaper.deleted_at.is_(None))
        .order_by(Wallpaper.created_at.desc())
    )).all()
    items = []
    for row in rows:
        rights = list(getattr(row, "rights_records", []) or [])
        revocation_reasons = [r.revocation_reason for r in rights if getattr(r, "revocation_reason", None)]
        items.append({
            "wallpaper": wallpaper_to_read(row),
            "submission_status": row.submission_status,
            "moderation_notes": row.moderation_notes,
            "moderated_at": row.moderated_at.isoformat() if row.moderated_at else None,
            "rights_verified": bool(getattr(row, "rights_verified", False)),
            "rights_statuses": [r.status for r in rights],
            "revocation_reason": revocation_reasons[0] if revocation_reasons else None,
        })
    return {"data": items, "total": len(items)}
