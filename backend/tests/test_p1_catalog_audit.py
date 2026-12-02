"""Tests for P1.4 Public Beta catalog readiness audit and demo showcase gating."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.scripts import audit_catalog as audit_cli
from app.services.catalog_audit import (
    UserEngagementSummary,
    build_catalog_audit_report,
    inspect_frontend_showcase,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def _make_rights(
    *,
    status: str = "verified",
    public_display_allowed: bool = True,
    downloads_allowed: bool = True,
    territory_scope: str = "worldwide",
    attribution_required: bool = True,
    required_credit: str | None = "Artist Credit",
    expires_at: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        rights_type="artwork",
        rights_holder_name="Creator Studio",
        license_name="Creator License",
        status=status,
        public_display_allowed=public_display_allowed,
        downloads_allowed=downloads_allowed,
        commercial_use_allowed=False,
        modifications_allowed=False,
        territory_scope=territory_scope,
        granted_at=NOW - timedelta(days=5),
        expires_at=expires_at,
        attribution_required=attribution_required,
        required_credit=required_credit,
    )


def _make_asset(
    variant: str,
    *,
    bucket: str | None = None,
    checksum_sha256: str | None = "a" * 64,
    size_bytes: int = 12345,
) -> SimpleNamespace:
    default_bucket = (
        settings.supabase_previews_bucket
        if variant in {"preview", "thumbnail"}
        else settings.supabase_originals_bucket
    )
    return SimpleNamespace(
        variant=variant,
        bucket=bucket or default_bucket,
        object_path=f"wallpapers/{uuid4().hex}/{variant}.webp",
        width=1920 if variant != "thumbnail" else 640,
        height=1080 if variant != "thumbnail" else 360,
        content_type="image/webp",
        size_bytes=size_bytes,
        checksum_sha256=checksum_sha256,
    )


def _make_wallpaper(
    *,
    public_id: str,
    title: str = "Sunset over Kyoto",
    anime_name: str = "Original Scenery",
    artist_name: str = "HanaKaze",
    license_name: str = "Verified Creator Permission",
    creator_username: str = "hanakaze",
    submission_status: str = "approved",
    is_active: bool = True,
    is_featured: bool = False,
    rights_verified: bool = True,
    deleted_at: datetime | None = None,
    category_active: bool = True,
    assets: list[SimpleNamespace] | None = None,
    rights_records: list[SimpleNamespace] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        public_id=public_id,
        title=title,
        anime_name=anime_name,
        artist_name=artist_name,
        license_name=license_name,
        license_url=None,
        source_url=None,
        resolution_label="1920x1080",
        width=1920,
        height=1080,
        submission_status=submission_status,
        is_active=is_active,
        is_featured=is_featured,
        rights_verified=rights_verified,
        deleted_at=deleted_at,
        category=SimpleNamespace(slug="landscape", is_active=category_active),
        creator=SimpleNamespace(username=creator_username),
        assets=assets
        if assets is not None
        else [
            _make_asset("thumbnail"),
            _make_asset("preview"),
            _make_asset("original"),
            _make_asset("2k"),
            _make_asset("1080p"),
            _make_asset("mobile"),
        ],
        rights_records=rights_records if rights_records is not None else [_make_rights()],
    )


def _make_collection(
    *,
    slug: str,
    title: str,
    is_active: bool = True,
    wallpapers: list[SimpleNamespace] | None = None,
) -> SimpleNamespace:
    links = [
        SimpleNamespace(wallpaper_id=wp.id, wallpaper=wp, sort_order=idx)
        for idx, wp in enumerate(wallpapers or [])
    ]
    return SimpleNamespace(
        slug=slug,
        title=title,
        subtitle="Curated gallery",
        description="Handpicked wallpapers.",
        is_active=is_active,
        wallpaper_links=links,
    )


def _engagement(*, pending_non_test: int = 0) -> UserEngagementSummary:
    return UserEngagementSummary(
        users_count=5,
        active_categories_count=8,
        favorites_count=1,
        downloads_count=10,
        newsletter_subscribers_count=1,
        pending_non_test_submissions_count=pending_non_test,
    )


def test_separates_test_artifacts_pending_user_art_and_verified_content():
    abstract_test = _make_wallpaper(
        public_id="wall-05aba8d652e5469395f7a938fd0c9334",
        title="Abstract Test Wallpaper",
        anime_name="Original Artwork",
        artist_name="Stoicdot",
        creator_username="stoic_test_02",
        assets=[
            _make_asset("thumbnail", checksum_sha256=None),
            _make_asset("preview", checksum_sha256=None),
            _make_asset("original"),
        ],
    )
    pending_test = _make_wallpaper(
        public_id="wall-b0ec7adb6f5343f1bf2f5b60727f0e51",
        title="Test Anime Wallpaper",
        anime_name="Test Anime",
        creator_username="stoic_test_02",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        assets=[],
        rights_records=[],
    )
    pending_real = _make_wallpaper(
        public_id="wall-real-pending",
        title="Lanterns in Rain",
        anime_name="Original Visual",
        creator_username="yuki_artist",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        assets=[],
        rights_records=[],
    )
    verified_real = _make_wallpaper(
        public_id="wall-real-01",
        title="Kyoto Dusk",
        creator_username="yuki_artist",
    )
    mvp_collection = _make_collection(
        slug="mvp-test-collection",
        title="MVP Test Collection",
        is_active=True,
        wallpapers=[abstract_test],
    )

    report = build_catalog_audit_report(
        [abstract_test, pending_test, pending_real, verified_real],
        [mvp_collection],
        user_engagement=_engagement(pending_non_test=1),
        min_verified_wallpapers=8,
        now=NOW,
    )

    by_id = {item.public_id: item for item in report.wallpapers}
    assert by_id[abstract_test.public_id].classification == "test_artifact"
    assert by_id[abstract_test.public_id].missing_checksum_variants == ("preview", "thumbnail")
    assert by_id[pending_test.public_id].classification == "test_artifact"
    assert by_id[pending_test.public_id].submission_status == "pending"
    assert by_id[pending_real.public_id].classification == "pending_submission"
    assert by_id[verified_real.public_id].classification == "verified_production"
    assert by_id[verified_real.public_id].ready_for_public_beta is True

    assert report.collections[0].classification == "test_artifact"
    assert report.verified_production_count == 1
    assert report.pending_non_test_count == 1
    assert report.published_test_wallpaper_count == 1
    assert report.active_test_collection_count == 1
    # Must NOT disable demo showcase while real verified content < threshold or test artifacts are active.
    assert report.demo_showcase_can_disable is False
    assert report.recommended_show_demo_showcase is True

    # Cleanup plan must keep strict phase order and preserve user data.
    phases = [step.phase for step in report.cleanup_plan]
    assert phases == sorted(phases)
    assert all(step.preserves_user_data for step in report.cleanup_plan)
    assert all(step.target_id != pending_real.public_id for step in report.cleanup_plan)


def test_revoked_or_incomplete_live_wallpaper_blocks_verified_status():
    revoked_wp = _make_wallpaper(
        public_id="wall-revoked-01",
        title="Autumn Shrine",
        rights_records=[_make_rights(status="revoked")],
    )
    missing_preview_wp = _make_wallpaper(
        public_id="wall-missing-preview-02",
        title="Neon Rain",
        assets=[_make_asset("original")],
    )
    missing_dl_wp = _make_wallpaper(
        public_id="wall-missing-dl-03",
        title="Mountain Torii",
        assets=[_make_asset("thumbnail"), _make_asset("preview")],
        rights_records=[_make_rights(downloads_allowed=True)],
    )
    display_only_wp = _make_wallpaper(
        public_id="wall-display-only-04",
        title="Display Only Commission",
        assets=[_make_asset("thumbnail"), _make_asset("preview")],
        rights_records=[_make_rights(downloads_allowed=False)],
    )

    report = build_catalog_audit_report(
        [revoked_wp, missing_preview_wp, missing_dl_wp, display_only_wp],
        [],
        user_engagement=_engagement(),
        min_verified_wallpapers=1,
        now=NOW,
    )

    by_id = {item.public_id: item for item in report.wallpapers}
    assert by_id[revoked_wp.public_id].classification == "published_incomplete"
    assert by_id[missing_preview_wp.public_id].classification == "published_incomplete"
    assert by_id[missing_dl_wp.public_id].classification == "published_incomplete"
    # Display-only wallpaper without downloads_allowed requires valid public previews, not download original.
    assert by_id[display_only_wp.public_id].classification == "verified_production"
    assert report.verified_production_count == 1
    assert report.published_incomplete_count == 3
    assert report.demo_showcase_can_disable is False


def test_demo_showcase_can_disable_only_when_verified_threshold_met_and_no_live_test_items():
    real_wallpapers = [
        _make_wallpaper(public_id=f"wall-prod-{idx}", title=f"Shinkai Sky {idx}")
        for idx in range(8)
    ]
    # Soft-unpublished historical test artifact is allowed cleanly.
    unpublished_test = _make_wallpaper(
        public_id="wall-05aba8d652e5469395f7a938fd0c9334",
        title="Abstract Test Wallpaper",
        is_active=False,
        is_featured=False,
    )
    unpublished_test_coll = _make_collection(
        slug="mvp-test-collection",
        title="MVP Test Collection",
        is_active=False,
        wallpapers=[unpublished_test],
    )
    curated_coll = _make_collection(
        slug="kyoto-evenings",
        title="Kyoto Evenings",
        is_active=True,
        wallpapers=real_wallpapers[:3],
    )

    report = build_catalog_audit_report(
        [*real_wallpapers, unpublished_test],
        [unpublished_test_coll, curated_coll],
        user_engagement=_engagement(),
        min_verified_wallpapers=8,
        now=NOW,
    )

    assert report.verified_production_count == 8
    assert report.published_test_wallpaper_count == 0
    assert report.active_test_collection_count == 0
    assert report.demo_showcase_can_disable is True
    assert report.recommended_show_demo_showcase is False
    assert curated_coll.slug == report.collections[1].slug
    assert report.collections[1].ready_for_public_beta is True


def test_frontend_showcase_inventory_and_fail_if_not_ready_exit_code(monkeypatch):
    frontend = inspect_frontend_showcase(REPO_ROOT)
    assert frontend.data_js_exists is True
    assert frontend.unsplash_url_count > 0
    assert frontend.demo_categories_count == 8
    assert frontend.demo_collections_count == 6
    assert frontend.demo_wallpapers_count == 23
    assert frontend.config_js_show_demo_showcase is True
    assert frontend.config_example_show_demo_showcase is True

    config_js = (REPO_ROOT / "js" / "config.js").read_text(encoding="utf-8")
    assert "showDemoShowcase" in config_js
    assert "ANIMEWALL_SHOW_DEMO_SHOWCASE" in config_js

    sample_report = build_catalog_audit_report(
        [],
        [],
        user_engagement=_engagement(),
        frontend_showcase=frontend,
        min_verified_wallpapers=8,
        now=NOW,
    )

    async def _fake_execute_audit(*, min_verified_wallpapers: int, repo_root: Path | None):
        return sample_report

    monkeypatch.setattr(audit_cli, "_execute_audit", _fake_execute_audit)
    assert audit_cli.main([]) == 0
    assert audit_cli.main(["--fail-if-not-ready"]) == 2
