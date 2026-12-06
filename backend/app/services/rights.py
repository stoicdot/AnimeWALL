
"""Permission checks for publishing and distributing wallpapers."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Sequence

from sqlalchemy import func, inspect
from sqlalchemy.exc import NoInspectionAvailable

from app.models.wallpaper import Wallpaper
from app.models.wallpaper_rights import WallpaperRights


RightsPurpose = Literal[
    "display",
    "download",
    "commercial",
    "modify",
]


@dataclass(frozen=True)
class RightsDecision:
    """Result of evaluating a wallpaper's rights records."""

    allowed: bool
    reasons: tuple[str, ...]


def evaluate_wallpaper_rights(
    rights_records: Sequence[WallpaperRights],
    required_rights_types: set[str],
    purpose: RightsPurpose = "display",
    *,
    now: datetime | None = None,
) -> RightsDecision:
    """Check whether recorded permissions satisfy a requested use.

    Initial policy:
    - Every wallpaper must have artwork rights.
    - Every required rights type must have a record.
    - Every attached rights record must be verified.
    - Permission must be currently effective and unexpired.
    - Only worldwide permissions are accepted for public publishing.
    - Required attribution must have credit text.
    """

    if purpose not in {
        "display",
        "download",
        "commercial",
        "modify",
    }:
        raise ValueError(f"Unsupported rights purpose: {purpose}")

    if not required_rights_types:
        raise ValueError("At least one required rights type must be provided.")

    required_types = set(required_rights_types)
    required_types.add("artwork")

    records = list(rights_records)
    reasons: list[str] = []

    current_time = now or datetime.now(timezone.utc)

    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("'now' must be timezone-aware.")

    # Every required rights type must have a record.
    available_types = {record.rights_type for record in records}
    missing_types = required_types - available_types

    for rights_type in sorted(missing_types):
        reasons.append(f"Missing required rights record: {rights_type}.")

    if not records:
        reasons.append("No rights records are attached to this wallpaper.")

    for record in records:
        holder = record.rights_holder_name or "Unknown rights holder"
        prefix = f"{record.rights_type} rights from {holder}"

        if record.status != "verified":
            reasons.append(f"{prefix} are not verified.")

        if not record.license_name.strip():
            reasons.append(f"{prefix} have no license name.")

        if not record.public_display_allowed:
            reasons.append(f"{prefix} do not permit public display.")

        # A worldwide site cannot safely assume restricted or unknown
        # territorial permissions apply to every visitor.
        if record.territory_scope != "worldwide":
            reasons.append(
                f"{prefix} do not have worldwide permission."
            )

        if record.granted_at is None:
            reasons.append(f"{prefix} have no recorded grant date.")
        else:
            granted_at = record.granted_at

            if granted_at.tzinfo is None or granted_at.utcoffset() is None:
                reasons.append(f"{prefix} have an invalid grant timestamp.")
            elif granted_at > current_time:
                reasons.append(f"{prefix} are not effective yet.")

        if record.expires_at is not None:
            expires_at = record.expires_at

            if expires_at.tzinfo is None or expires_at.utcoffset() is None:
                reasons.append(f"{prefix} have an invalid expiry timestamp.")
            elif expires_at <= current_time:
                reasons.append(f"{prefix} have expired.")

        if record.attribution_required and not (
            record.required_credit and record.required_credit.strip()
        ):
            reasons.append(f"{prefix} require missing attribution text.")

        if purpose == "download" and not record.downloads_allowed:
            reasons.append(f"{prefix} do not permit downloads.")

        if purpose == "commercial" and not record.commercial_use_allowed:
            reasons.append(f"{prefix} do not permit commercial use.")

        if purpose == "modify" and not record.modifications_allowed:
            reasons.append(f"{prefix} do not permit modifications.")

    return RightsDecision(
        allowed=len(reasons) == 0,
        reasons=tuple(reasons),
    )


def public_wallpaper_rights_filters(now: datetime | None = None) -> tuple[Any, ...]:
    """SQLAlchemy filters enforcing active, verified, and currently unexpired display rights."""
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("'now' must be timezone-aware.")

    has_artwork_record = Wallpaper.rights_records.any(
        WallpaperRights.rights_type == "artwork"
    )
    has_invalid_or_expired_record = Wallpaper.rights_records.any(
        (WallpaperRights.status != "verified")
        | WallpaperRights.public_display_allowed.is_(False)
        | (WallpaperRights.territory_scope != "worldwide")
        | WallpaperRights.granted_at.is_(None)
        | (WallpaperRights.granted_at > current_time)
        | (
            WallpaperRights.expires_at.is_not(None)
            & (WallpaperRights.expires_at <= current_time)
        )
        | (
            WallpaperRights.attribution_required.is_(True)
            & (
                WallpaperRights.required_credit.is_(None)
                | (func.btrim(WallpaperRights.required_credit) == "")
            )
        )
    )
    return (
        Wallpaper.is_active.is_(True),
        Wallpaper.rights_verified.is_(True),
        Wallpaper.submission_status == "approved",
        Wallpaper.deleted_at.is_(None),
        has_artwork_record,
        ~has_invalid_or_expired_record,
    )


def summarize_rights_expiry(
    expires_at: datetime | None,
    *,
    now: datetime | None = None,
    soon_days: int = 14,
) -> tuple[bool, str]:
    """Return (is_expired, status_label) for a rights expiry timestamp."""
    if expires_at is None:
        return False, "no_expiry"
    current_time = now or datetime.now(timezone.utc)
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        return True, "invalid"
    if expires_at <= current_time:
        return True, "expired"
    if expires_at <= current_time + timedelta(days=soon_days):
        return False, "expiring_soon"
    return False, "active"


def is_wallpaper_publicly_displayable(
    wallpaper: Wallpaper | Any,
    *,
    now: datetime | None = None,
) -> bool:
    """Verify in-memory that a wallpaper, its category, and all rights allow public display."""
    if not wallpaper:
        return False
    category = getattr(wallpaper, "category", None)
    if (
        not getattr(wallpaper, "is_active", False)
        or not getattr(wallpaper, "rights_verified", False)
        or getattr(wallpaper, "submission_status", None) != "approved"
        or getattr(wallpaper, "deleted_at", None) is not None
        or category is None
        or not getattr(category, "is_active", False)
    ):
        return False

    try:
        state = inspect(wallpaper)
    except NoInspectionAvailable:
        rights_records = getattr(wallpaper, "rights_records", None)
        if rights_records is None:
            return False
    else:
        if "rights_records" in state.unloaded:
            return False
        rights_records = wallpaper.rights_records

    return evaluate_wallpaper_rights(
        rights_records,
        {"artwork"},
        purpose="display",
        now=now,
    ).allowed
