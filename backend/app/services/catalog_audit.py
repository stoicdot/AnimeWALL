"""Read-only catalog readiness, rights compliance, and demo showcase audit service."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.category import Category
from app.models.collection import Collection, CollectionWallpaper
from app.models.download import WallpaperDownload
from app.models.favorite import Favorite
from app.models.newsletter import NewsletterSubscriber
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.services.rights import evaluate_wallpaper_rights

DEFAULT_MIN_VERIFIED_WALLPAPERS = 8
_TEST_WORD_RE = re.compile(r"\b(?:test|mvp|dummy|fixture|placeholder)\b", re.IGNORECASE)
_TEST_USERNAME_RE = re.compile(r"(?:^test[_-]|[_-]test[_-]?|[_-]test$|^mvp[_-])", re.IGNORECASE)
_UNSPLASH_URL_RE = re.compile(r"https://images\.unsplash\.com/[^\s\"']+")
_DOWNLOAD_VARIANTS = ("original", "2k", "1080p", "mobile")


@dataclass(frozen=True)
class WallpaperAuditItem:
    """Read-only readiness audit summary for one wallpaper record."""

    public_id: str
    title: str
    anime_name: str
    artist_name: str | None
    category_slug: str | None
    creator_username: str | None
    submission_status: str
    is_active: bool
    is_featured: bool
    rights_verified: bool
    is_deleted: bool
    classification: str
    is_test_artifact: bool
    test_signals: tuple[str, ...]
    display_rights_allowed: bool
    download_rights_allowed: bool
    rights_reasons: tuple[str, ...]
    has_valid_metadata: bool
    metadata_issues: tuple[str, ...]
    has_valid_previews: bool
    has_download_original: bool
    present_variants: tuple[str, ...]
    missing_variants: tuple[str, ...]
    missing_checksum_variants: tuple[str, ...]
    asset_issues: tuple[str, ...]
    ready_for_public_beta: bool


@dataclass(frozen=True)
class CollectionAuditItem:
    """Read-only readiness audit summary for one collection record."""

    slug: str
    title: str
    is_active: bool
    item_count: int
    wallpaper_public_ids: tuple[str, ...]
    classification: str
    is_test_artifact: bool
    test_signals: tuple[str, ...]
    ready_for_public_beta: bool


@dataclass(frozen=True)
class FrontendShowcaseAudit:
    """Read-only inventory of static frontend Unsplash demo entries and toggle state."""

    data_js_exists: bool
    unsplash_url_count: int
    unsplash_unique_url_count: int
    demo_categories_count: int
    demo_collections_count: int
    demo_wallpapers_count: int
    config_js_show_demo_showcase: bool | None
    config_example_show_demo_showcase: bool | None


@dataclass(frozen=True)
class CleanupAction:
    """Recommended non-destructive cleanup step awaiting explicit approval."""

    phase: str
    target_type: str
    target_id: str
    title: str
    action: str
    reason: str
    preserves_user_data: bool


@dataclass(frozen=True)
class UserEngagementSummary:
    """Counts of existing user records and activity that must be preserved."""

    users_count: int
    active_categories_count: int
    favorites_count: int
    downloads_count: int
    newsletter_subscribers_count: int
    pending_non_test_submissions_count: int


@dataclass(frozen=True)
class CatalogAuditReport:
    """Complete read-only Public Beta catalog readiness report."""

    audited_at: str
    min_verified_wallpapers: int
    total_non_deleted_wallpapers: int
    verified_production_count: int
    published_incomplete_count: int
    pending_non_test_count: int
    test_wallpaper_count: int
    published_test_wallpaper_count: int
    active_test_collection_count: int
    demo_showcase_can_disable: bool
    recommended_show_demo_showcase: bool
    readiness_blockers: tuple[str, ...]
    wallpapers: tuple[WallpaperAuditItem, ...]
    collections: tuple[CollectionAuditItem, ...]
    user_engagement: UserEngagementSummary
    frontend_showcase: FrontendShowcaseAudit | None
    cleanup_plan: tuple[CleanupAction, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize report into JSON-compatible primitives."""
        return asdict(self)


def detect_wallpaper_test_signals(wallpaper: Wallpaper) -> tuple[str, ...]:
    """Identify unambiguous test/MVP markers without touching real artwork."""
    signals: list[str] = []
    text_fields = {
        "title": wallpaper.title,
        "anime_name": wallpaper.anime_name,
        "artist_name": wallpaper.artist_name,
        "license_name": wallpaper.license_name,
        "public_id": wallpaper.public_id,
    }
    for field_name, value in text_fields.items():
        if value and _TEST_WORD_RE.search(value):
            signals.append(f"{field_name} matches test marker")

    creator = getattr(wallpaper, "creator", None)
    creator_username = getattr(creator, "username", None)
    if creator_username and _TEST_USERNAME_RE.search(creator_username):
        signals.append(f"creator '{creator_username}' matches test account pattern")

    for url_field in ("license_url", "source_url"):
        raw_url = getattr(wallpaper, url_field, None)
        if raw_url and any(host in raw_url.lower() for host in ("example.com", "example.org", "localhost")):
            signals.append(f"{url_field} points to placeholder host")

    return tuple(signals)


def detect_collection_test_signals(
    collection: Collection,
    wallpaper_is_test_by_id: dict[Any, bool],
) -> tuple[str, ...]:
    """Identify test/MVP collection markers or collections composed purely of test items."""
    signals: list[str] = []
    for field_name in ("slug", "title", "subtitle", "description"):
        value = getattr(collection, field_name, None)
        if value and _TEST_WORD_RE.search(value):
            signals.append(f"{field_name} matches test marker")

    linked_ids = [link.wallpaper_id for link in (collection.wallpaper_links or [])]
    if linked_ids and all(wallpaper_is_test_by_id.get(wid, False) for wid in linked_ids):
        signals.append("collection links exclusively to test wallpapers")

    return tuple(signals)


def evaluate_wallpaper_audit(
    wallpaper: Wallpaper,
    *,
    previews_bucket: str | None = None,
    originals_bucket: str | None = None,
    now: datetime | None = None,
) -> WallpaperAuditItem:
    """Evaluate rights, metadata, assets, and classification for a single wallpaper."""
    current_time = now or datetime.now(timezone.utc)
    preview_bucket_name = previews_bucket or settings.supabase_previews_bucket
    original_bucket_name = originals_bucket or settings.supabase_originals_bucket

    category = getattr(wallpaper, "category", None)
    creator = getattr(wallpaper, "creator", None)
    rights_records = list(getattr(wallpaper, "rights_records", []) or [])
    assets = list(getattr(wallpaper, "assets", []) or [])

    test_signals = detect_wallpaper_test_signals(wallpaper)
    is_test = len(test_signals) > 0

    display_decision = evaluate_wallpaper_rights(
        rights_records,
        {"artwork"},
        purpose="display",
        now=current_time,
    )
    download_decision = evaluate_wallpaper_rights(
        rights_records,
        {"artwork"},
        purpose="download",
        now=current_time,
    )

    rights_reasons: list[str] = list(display_decision.reasons)
    for reason in download_decision.reasons:
        if reason not in rights_reasons:
            rights_reasons.append(reason)

    metadata_issues: list[str] = []
    if not (wallpaper.title or "").strip():
        metadata_issues.append("Missing title.")
    if not (wallpaper.anime_name or "").strip():
        metadata_issues.append("Missing anime_name.")
    if not (wallpaper.license_name or "").strip():
        metadata_issues.append("Missing license_name.")
    if not (wallpaper.resolution_label or "").strip():
        metadata_issues.append("Missing resolution_label.")
    if wallpaper.width <= 0 or wallpaper.height <= 0:
        metadata_issues.append("Invalid dimensions.")
    if category is None or not getattr(category, "is_active", False):
        metadata_issues.append("Category missing or inactive.")

    assets_by_variant = {asset.variant: asset for asset in assets}
    present_variants = tuple(sorted(assets_by_variant.keys()))
    missing_variants: list[str] = []
    missing_checksums: list[str] = []
    asset_issues: list[str] = []

    for variant in ("preview", "thumbnail"):
        asset = assets_by_variant.get(variant)
        if asset is None:
            missing_variants.append(variant)
            asset_issues.append(f"Missing public {variant} asset.")
        else:
            if asset.bucket != preview_bucket_name:
                asset_issues.append(
                    f"Public {variant} stored in unexpected bucket '{asset.bucket}'."
                )
            if asset.size_bytes <= 0 or asset.width <= 0 or asset.height <= 0:
                asset_issues.append(f"Invalid size or dimensions for {variant} asset.")
            if not asset.checksum_sha256:
                missing_checksums.append(variant)

    has_valid_previews = (
        "preview" in assets_by_variant
        and "thumbnail" in assets_by_variant
        and not any(
            issue.startswith(("Missing public ", "Public ", "Invalid size or dimensions for preview", "Invalid size or dimensions for thumbnail"))
            for issue in asset_issues
        )
    )

    original_asset = assets_by_variant.get("original")
    has_download_original = False
    if download_decision.allowed:
        if original_asset is None:
            missing_variants.append("original")
            asset_issues.append("Download permitted but missing original asset.")
        else:
            if original_asset.bucket != original_bucket_name:
                asset_issues.append(
                    f"Downloadable original stored in unexpected bucket '{original_asset.bucket}'."
                )
            if original_asset.size_bytes <= 0 or original_asset.width <= 0 or original_asset.height <= 0:
                asset_issues.append("Invalid size or dimensions for original asset.")
            else:
                has_download_original = original_asset.bucket == original_bucket_name
            if not original_asset.checksum_sha256:
                missing_checksums.append("original")

        for variant in ("2k", "1080p", "mobile"):
            variant_asset = assets_by_variant.get(variant)
            if variant_asset is None:
                missing_variants.append(variant)
            else:
                if variant_asset.bucket != original_bucket_name:
                    asset_issues.append(
                        f"Downloadable {variant} stored in unexpected bucket '{variant_asset.bucket}'."
                    )
                if not variant_asset.checksum_sha256:
                    missing_checksums.append(variant)

    # Sort checksum missing variants deterministically without duplicates.
    deduped_missing_checksums = tuple(sorted(set(missing_checksums)))
    deduped_missing_variants = tuple(
        variant
        for variant in ("preview", "thumbnail", *_DOWNLOAD_VARIANTS)
        if variant in set(missing_variants)
    )

    is_deleted = wallpaper.deleted_at is not None
    metadata_ok = len(metadata_issues) == 0
    assets_ok = has_valid_previews and (
        not download_decision.allowed or has_download_original
    )
    ready_for_public_beta = (
        not is_deleted
        and not is_test
        and wallpaper.submission_status == "approved"
        and bool(wallpaper.is_active)
        and bool(wallpaper.rights_verified)
        and display_decision.allowed
        and metadata_ok
        and assets_ok
    )

    if is_deleted:
        classification = "deleted"
    elif is_test:
        classification = "test_artifact"
    elif wallpaper.submission_status == "pending":
        classification = "pending_submission"
    elif ready_for_public_beta:
        classification = "verified_production"
    elif wallpaper.is_active and wallpaper.submission_status == "approved":
        classification = "published_incomplete"
    else:
        classification = "rejected_or_inactive"

    return WallpaperAuditItem(
        public_id=wallpaper.public_id,
        title=wallpaper.title,
        anime_name=wallpaper.anime_name,
        artist_name=wallpaper.artist_name,
        category_slug=getattr(category, "slug", None),
        creator_username=getattr(creator, "username", None),
        submission_status=wallpaper.submission_status,
        is_active=bool(wallpaper.is_active),
        is_featured=bool(wallpaper.is_featured),
        rights_verified=bool(wallpaper.rights_verified),
        is_deleted=is_deleted,
        classification=classification,
        is_test_artifact=is_test,
        test_signals=test_signals,
        display_rights_allowed=display_decision.allowed,
        download_rights_allowed=download_decision.allowed,
        rights_reasons=tuple(rights_reasons),
        has_valid_metadata=metadata_ok,
        metadata_issues=tuple(metadata_issues),
        has_valid_previews=has_valid_previews,
        has_download_original=has_download_original,
        present_variants=present_variants,
        missing_variants=deduped_missing_variants,
        missing_checksum_variants=deduped_missing_checksums,
        asset_issues=tuple(asset_issues),
        ready_for_public_beta=ready_for_public_beta,
    )


def inspect_frontend_showcase(repo_root: Path) -> FrontendShowcaseAudit:
    """Inspect static Unsplash showcase entries and SHOW_DEMO_SHOWCASE defaults."""
    data_js_path = repo_root / "js" / "data.js"
    config_js_path = repo_root / "js" / "config.js"
    config_example_path = repo_root / "js" / "config.example.js"

    if not data_js_path.exists():
        return FrontendShowcaseAudit(
            data_js_exists=False,
            unsplash_url_count=0,
            unsplash_unique_url_count=0,
            demo_categories_count=0,
            demo_collections_count=0,
            demo_wallpapers_count=0,
            config_js_show_demo_showcase=_read_show_demo_flag(config_js_path),
            config_example_show_demo_showcase=_read_show_demo_flag(config_example_path),
        )

    data_text = data_js_path.read_text(encoding="utf-8")
    urls = _UNSPLASH_URL_RE.findall(data_text)
    categories_section = _slice_between(data_text, "const CATEGORIES_DATA", "const COLLECTIONS_DATA")
    collections_section = _slice_between(data_text, "const COLLECTIONS_DATA", "const WALLPAPERS_DATA")
    wallpapers_section = _slice_after(data_text, "const WALLPAPERS_DATA")

    return FrontendShowcaseAudit(
        data_js_exists=True,
        unsplash_url_count=len(urls),
        unsplash_unique_url_count=len(set(urls)),
        demo_categories_count=len(re.findall(r'id:\s*"[a-z0-9-]+"', categories_section)),
        demo_collections_count=len(re.findall(r'id:\s*"[a-z0-9-]+"', collections_section)),
        demo_wallpapers_count=len(re.findall(r'id:\s*"wall-[^"]+"', wallpapers_section)),
        config_js_show_demo_showcase=_read_show_demo_flag(config_js_path),
        config_example_show_demo_showcase=_read_show_demo_flag(config_example_path),
    )


def _slice_between(source: str, start_marker: str, end_marker: str) -> str:
    start_idx = source.find(start_marker)
    if start_idx == -1:
        return ""
    end_idx = source.find(end_marker, start_idx)
    return source[start_idx:end_idx] if end_idx != -1 else source[start_idx:]


def _slice_after(source: str, start_marker: str) -> str:
    start_idx = source.find(start_marker)
    return source[start_idx:] if start_idx != -1 else ""


def _read_show_demo_flag(path: Path) -> bool | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    # Strip JS comments so documentation examples never masquerade as active config.
    stripped = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    stripped = re.sub(r"//.*?$", "", stripped, flags=re.MULTILINE)
    direct = re.search(
        r"ANIMEWALL_SHOW_DEMO_SHOWCASE\s*=\s*(true|false)",
        stripped,
        re.IGNORECASE,
    )
    if direct:
        return direct.group(1).lower() == "true"
    default_expr = re.search(
        r"showDemoShowcase\s*===\s*'boolean'\s*\?\s*existing\.showDemoShowcase\s*:\s*(true|false)",
        stripped,
    )
    if default_expr:
        return default_expr.group(1).lower() == "true"
    return None


def build_cleanup_plan(
    wallpapers: Sequence[WallpaperAuditItem],
    collections: Sequence[CollectionAuditItem],
    *,
    verified_production_count: int,
    min_verified_wallpapers: int,
) -> tuple[CleanupAction, ...]:
    """Generate a non-destructive step-by-step cleanup plan for admin approval."""
    actions: list[CleanupAction] = []

    for coll in collections:
        if coll.is_test_artifact and coll.is_active:
            actions.append(
                CleanupAction(
                    phase="1_unpublish_test_collections",
                    target_type="collection",
                    target_id=coll.slug,
                    title=coll.title,
                    action="Set is_active = false (soft-unpublish after real catalog curation or immediate beta prep).",
                    reason="; ".join(coll.test_signals),
                    preserves_user_data=True,
                )
            )

    for item in wallpapers:
        if item.is_deleted:
            continue
        if item.is_test_artifact and item.is_active:
            actions.append(
                CleanupAction(
                    phase="2_unpublish_test_wallpapers",
                    target_type="wallpaper",
                    target_id=item.public_id,
                    title=item.title,
                    action=(
                        "Set is_active = false, is_featured = false via admin moderation "
                        "(or rights takedown) without deleting rows, preserving historical "
                        "favorites and download audit references."
                    ),
                    reason="; ".join(item.test_signals),
                    preserves_user_data=True,
                )
            )
        elif item.is_test_artifact and item.submission_status == "pending":
            actions.append(
                CleanupAction(
                    phase="3_triage_test_pending_submissions",
                    target_type="wallpaper",
                    target_id=item.public_id,
                    title=item.title,
                    action=(
                        "Archive/reject test pending submission via admin review only after explicit "
                        "approval; never auto-approve pending artwork."
                    ),
                    reason="; ".join(item.test_signals),
                    preserves_user_data=True,
                )
            )
        elif item.classification == "published_incomplete":
            issues = [*item.rights_reasons, *item.metadata_issues, *item.asset_issues]
            actions.append(
                CleanupAction(
                    phase="4_remediate_incomplete_live_wallpapers",
                    target_type="wallpaper",
                    target_id=item.public_id,
                    title=item.title,
                    action=(
                        "Repair missing rights/metadata/assets or temporarily set is_active = false "
                        "before disabling demo showcase."
                    ),
                    reason="; ".join(issues) or "Incomplete production readiness checks.",
                    preserves_user_data=True,
                )
            )

    if verified_production_count < min_verified_wallpapers:
        actions.append(
            CleanupAction(
                phase="5_curate_verified_catalog",
                target_type="catalog",
                target_id="public_beta_threshold",
                title="Public Beta Minimum Verified Artwork Threshold",
                action=(
                    f"Upload, verify distribution rights, and approve at least "
                    f"{min_verified_wallpapers - verified_production_count} more verified non-test "
                    f"wallpapers (target >= {min_verified_wallpapers}) across core categories."
                ),
                reason=(
                    f"Currently {verified_production_count} verified non-test wallpapers live; "
                    f"keep SHOW_DEMO_SHOWCASE enabled until threshold is met."
                ),
                preserves_user_data=True,
            )
        )

    actions.append(
        CleanupAction(
            phase="6_disable_demo_showcase",
            target_type="frontend_config",
            target_id="ANIMEWALL_SHOW_DEMO_SHOWCASE",
            title="Production Frontend Showcase Flag",
            action=(
                "Set window.ANIMEWALL_SHOW_DEMO_SHOWCASE = false in production deploy js/config.js "
                "ONLY after phases 1-5 complete and verified_production_count >= threshold."
            ),
            reason="Prevents external Unsplash demo URLs from appearing alongside verified live artwork.",
            preserves_user_data=True,
        )
    )

    actions.sort(key=lambda item: item.phase)
    return tuple(actions)


def build_catalog_audit_report(
    wallpapers: Sequence[Wallpaper],
    collections: Sequence[Collection],
    *,
    user_engagement: UserEngagementSummary,
    frontend_showcase: FrontendShowcaseAudit | None = None,
    min_verified_wallpapers: int = DEFAULT_MIN_VERIFIED_WALLPAPERS,
    previews_bucket: str | None = None,
    originals_bucket: str | None = None,
    now: datetime | None = None,
) -> CatalogAuditReport:
    """Build a complete read-only catalog readiness report from ORM snapshots."""
    if min_verified_wallpapers < 1:
        raise ValueError("min_verified_wallpapers must be >= 1.")

    current_time = now or datetime.now(timezone.utc)
    wallpaper_audits = tuple(
        evaluate_wallpaper_audit(
            wallpaper,
            previews_bucket=previews_bucket,
            originals_bucket=originals_bucket,
            now=current_time,
        )
        for wallpaper in wallpapers
    )
    wallpaper_is_test_by_id = {
        wallpaper.id: audit.is_test_artifact
        for wallpaper, audit in zip(wallpapers, wallpaper_audits)
    }
    wallpaper_ready_by_id = {
        wallpaper.id: audit.ready_for_public_beta
        for wallpaper, audit in zip(wallpapers, wallpaper_audits)
    }

    collection_audits: list[CollectionAuditItem] = []
    for coll in collections:
        test_signals = detect_collection_test_signals(coll, wallpaper_is_test_by_id)
        is_test = len(test_signals) > 0
        linked_public_ids = tuple(
            link.wallpaper.public_id
            for link in (coll.wallpaper_links or [])
            if getattr(link, "wallpaper", None) is not None
        )
        has_verified_items = any(
            wallpaper_ready_by_id.get(link.wallpaper_id, False)
            for link in (coll.wallpaper_links or [])
        )
        ready = bool(coll.is_active) and not is_test and has_verified_items
        classification = "test_artifact" if is_test else (
            "verified_production" if ready else "inactive_or_unpopulated"
        )
        collection_audits.append(
            CollectionAuditItem(
                slug=coll.slug,
                title=coll.title,
                is_active=bool(coll.is_active),
                item_count=len(coll.wallpaper_links or []),
                wallpaper_public_ids=linked_public_ids,
                classification=classification,
                is_test_artifact=is_test,
                test_signals=test_signals,
                ready_for_public_beta=ready,
            )
        )

    non_deleted = [item for item in wallpaper_audits if not item.is_deleted]
    verified_production_count = sum(
        1 for item in non_deleted if item.classification == "verified_production"
    )
    published_incomplete_count = sum(
        1 for item in non_deleted if item.classification == "published_incomplete"
    )
    pending_non_test_count = sum(
        1 for item in non_deleted if item.classification == "pending_submission"
    )
    test_wallpaper_count = sum(1 for item in non_deleted if item.is_test_artifact)
    published_test_wallpaper_count = sum(
        1 for item in non_deleted if item.is_test_artifact and item.is_active
    )
    active_test_collection_count = sum(
        1 for coll in collection_audits if coll.is_test_artifact and coll.is_active
    )

    blockers: list[str] = []
    if verified_production_count < min_verified_wallpapers:
        blockers.append(
            f"Only {verified_production_count}/{min_verified_wallpapers} verified non-test wallpapers are published."
        )
    if published_test_wallpaper_count > 0:
        blockers.append(
            f"{published_test_wallpaper_count} active test wallpaper(s) remain published."
        )
    if active_test_collection_count > 0:
        blockers.append(
            f"{active_test_collection_count} active test collection(s) remain published."
        )
    if published_incomplete_count > 0:
        blockers.append(
            f"{published_incomplete_count} live wallpaper(s) fail metadata, asset, or rights readiness checks."
        )

    can_disable_demo = len(blockers) == 0
    cleanup_plan = build_cleanup_plan(
        wallpaper_audits,
        collection_audits,
        verified_production_count=verified_production_count,
        min_verified_wallpapers=min_verified_wallpapers,
    )

    return CatalogAuditReport(
        audited_at=current_time.isoformat(),
        min_verified_wallpapers=min_verified_wallpapers,
        total_non_deleted_wallpapers=len(non_deleted),
        verified_production_count=verified_production_count,
        published_incomplete_count=published_incomplete_count,
        pending_non_test_count=pending_non_test_count,
        test_wallpaper_count=test_wallpaper_count,
        published_test_wallpaper_count=published_test_wallpaper_count,
        active_test_collection_count=active_test_collection_count,
        demo_showcase_can_disable=can_disable_demo,
        recommended_show_demo_showcase=not can_disable_demo,
        readiness_blockers=tuple(blockers),
        wallpapers=wallpaper_audits,
        collections=tuple(collection_audits),
        user_engagement=user_engagement,
        frontend_showcase=frontend_showcase,
        cleanup_plan=cleanup_plan,
    )


async def run_catalog_audit(
    session: AsyncSession,
    *,
    repo_root: Path | None = None,
    min_verified_wallpapers: int = DEFAULT_MIN_VERIFIED_WALLPAPERS,
    now: datetime | None = None,
) -> CatalogAuditReport:
    """Execute a strictly read-only audit against the PostgreSQL catalog."""
    wallpapers = list(
        (
            await session.scalars(
                select(Wallpaper)
                .options(
                    selectinload(Wallpaper.category),
                    selectinload(Wallpaper.creator),
                    selectinload(Wallpaper.assets),
                    selectinload(Wallpaper.rights_records),
                )
                .order_by(Wallpaper.created_at.asc())
            )
        ).all()
    )
    collections = list(
        (
            await session.scalars(
                select(Collection)
                .options(
                    selectinload(Collection.wallpaper_links).selectinload(
                        CollectionWallpaper.wallpaper
                    )
                )
                .order_by(Collection.sort_order.asc(), Collection.created_at.asc())
            )
        ).all()
    )

    users_count = int(await session.scalar(select(func.count(User.id))) or 0)
    active_categories_count = int(
        await session.scalar(
            select(func.count(Category.id)).where(Category.is_active.is_(True))
        )
        or 0
    )
    favorites_count = int(await session.scalar(select(func.count(Favorite.id))) or 0)
    downloads_count = int(
        await session.scalar(select(func.count(WallpaperDownload.id))) or 0
    )
    newsletter_count = int(
        await session.scalar(select(func.count(NewsletterSubscriber.id))) or 0
    )

    preliminary = build_catalog_audit_report(
        wallpapers,
        collections,
        user_engagement=UserEngagementSummary(
            users_count=users_count,
            active_categories_count=active_categories_count,
            favorites_count=favorites_count,
            downloads_count=downloads_count,
            newsletter_subscribers_count=newsletter_count,
            pending_non_test_submissions_count=0,
        ),
        frontend_showcase=inspect_frontend_showcase(repo_root) if repo_root else None,
        min_verified_wallpapers=min_verified_wallpapers,
        now=now,
    )
    pending_non_test = sum(
        1
        for item in preliminary.wallpapers
        if not item.is_deleted and item.classification == "pending_submission"
    )
    return CatalogAuditReport(
        **{
            **asdict_shallow(preliminary),
            "user_engagement": UserEngagementSummary(
                users_count=users_count,
                active_categories_count=active_categories_count,
                favorites_count=favorites_count,
                downloads_count=downloads_count,
                newsletter_subscribers_count=newsletter_count,
                pending_non_test_submissions_count=pending_non_test,
            ),
        }
    )


def asdict_shallow(report: CatalogAuditReport) -> dict[str, Any]:
    """Return top-level fields of CatalogAuditReport without deep-converting nested dataclasses."""
    return {
        field_name: getattr(report, field_name)
        for field_name in report.__dataclass_fields__
    }
