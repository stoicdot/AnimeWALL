"""Regression tests for P0.1: Copyright & Rights Revocation / Expiry Enforcement."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.database import get_db
from app.dependencies import get_current_admin
from app.main import app
from app.models.category import Category
from app.models.collection import Collection, CollectionWallpaper
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_asset import WallpaperAsset
from app.models.wallpaper_rights import WallpaperRights
from app.services.collections import collection_to_read
from app.services.rights import (
    is_wallpaper_publicly_displayable,
    public_wallpaper_rights_filters,
)
from app.services.storage import StorageError, upload_image


NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


def _make_rights(**overrides):
    data = {
        "id": uuid4(),
        "wallpaper_id": uuid4(),
        "rights_type": "artwork",
        "rights_holder_name": "Creator",
        "license_name": "Verified Written License",
        "license_url": None,
        "source_url": None,
        "permission_evidence_path": None,
        "public_display_allowed": True,
        "commercial_use_allowed": False,
        "downloads_allowed": True,
        "modifications_allowed": False,
        "attribution_required": False,
        "required_credit": None,
        "territory_scope": "worldwide",
        "territory_details": None,
        "granted_at": NOW - timedelta(days=5),
        "expires_at": None,
        "status": "verified",
        "review_notes": None,
        "reviewed_by": None,
        "reviewed_at": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _make_asset(variant, bucket, object_path):
    return SimpleNamespace(
        id=uuid4(),
        variant=variant,
        bucket=bucket,
        object_path=object_path,
        width=1920,
        height=1080,
        content_type="image/webp",
        size_bytes=12345,
    )


def _make_wallpaper(*, is_active=True, rights_verified=True, is_featured=True, rights_records=None, assets=None):
    wid = uuid4()
    cat = SimpleNamespace(id=uuid4(), slug="minimalist", name="Minimalist", is_active=True)
    return SimpleNamespace(
        id=wid,
        public_id=f"wall-{wid.hex[:16]}",
        title="Test Rights Artwork",
        description="Desc",
        anime_name="Original",
        artist_name="Tester",
        category_id=cat.id,
        category=cat,
        width=1920,
        height=1080,
        aspect_ratio="16:9",
        resolution_label="1920x1080",
        orientation="landscape",
        license_name="Verified",
        license_url=None,
        attribution_text=None,
        source_url=None,
        is_featured=is_featured,
        is_active=is_active,
        rights_verified=rights_verified,
        deleted_at=None,
        submission_status="approved",
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        storage_cleanup_pending=False,
        download_count=0,
        favorite_count=0,
        view_count=0,
        tags=[],
        colors=[],
        created_at=NOW,
        assets=assets if assets is not None else [],
        rights_records=rights_records if rights_records is not None else [_make_rights(wallpaper_id=wid)],
    )


def test_public_wallpaper_rights_filters_enforce_status_and_expiry():
    clauses = public_wallpaper_rights_filters(now=NOW)
    compiled = " AND ".join(str(c) for c in clauses)
    assert "wallpapers.is_active" in compiled
    assert "wallpapers.rights_verified" in compiled
    assert "wallpapers.deleted_at" in compiled
    assert "wallpaper_rights.status" in compiled
    assert "wallpaper_rights.expires_at" in compiled
    assert "wallpaper_rights.public_display_allowed" in compiled
    assert "wallpaper_rights.territory_scope" in compiled


def test_is_wallpaper_publicly_displayable_blocks_revoked_and_expired():
    valid_w = _make_wallpaper()
    assert is_wallpaper_publicly_displayable(valid_w, now=NOW) is True

    revoked_w = _make_wallpaper(rights_records=[_make_rights(status="revoked")])
    assert is_wallpaper_publicly_displayable(revoked_w, now=NOW) is False

    expired_w = _make_wallpaper(rights_records=[_make_rights(expires_at=NOW - timedelta(minutes=1))])
    assert is_wallpaper_publicly_displayable(expired_w, now=NOW) is False

    no_rights_w = _make_wallpaper(rights_records=[])
    assert is_wallpaper_publicly_displayable(no_rights_w, now=NOW) is False


def test_collection_to_read_excludes_revoked_and_expired_wallpapers():
    valid_w = _make_wallpaper()
    revoked_w = _make_wallpaper(rights_records=[_make_rights(status="revoked")])
    expired_w = _make_wallpaper(rights_records=[_make_rights(expires_at=datetime.now(timezone.utc) - timedelta(seconds=10))])

    coll = SimpleNamespace(
        id=uuid4(),
        slug="test-coll",
        title="Test Collection",
        kanji="集",
        subtitle="Sub",
        description="Desc",
        curator_note=None,
        cover_path=None,
        wallpaper_links=[
            SimpleNamespace(wallpaper=valid_w),
            SimpleNamespace(wallpaper=revoked_w),
            SimpleNamespace(wallpaper=expired_w),
        ],
    )

    with patch("app.services.serializers.get_public_image_url", return_value=None):
        read = collection_to_read(coll)

    assert read.wallpaper_count == 1
    assert [w.public_id for w in read.wallpapers] == [valid_w.public_id]


@pytest.mark.asyncio
async def test_upload_image_passes_optional_cache_control():
    with patch("app.services.storage.get_storage_client") as mock_client:
        storage = MagicMock()
        bucket = MagicMock()
        mock_client.return_value = storage
        storage.storage.from_.return_value = bucket

        await upload_image(
            file_bytes=b"webp-bytes",
            object_path="wallpapers/wall-1/r-abc/preview.webp",
            content_type="image/webp",
            bucket="wallpaper-previews",
            cache_control="60",
        )

        bucket.upload.assert_called_once_with(
            path="wallpapers/wall-1/r-abc/preview.webp",
            file=b"webp-bytes",
            file_options={"content-type": "image/webp", "upsert": "false", "cache-control": "60"},
        )


@pytest.mark.asyncio
async def test_review_rights_revocation_deactivates_and_removes_public_previews_preserving_originals():
    pub_preview = _make_asset("preview", settings.supabase_previews_bucket, "wallpapers/wall-1/r-old/preview.webp")
    pub_thumb = _make_asset("thumbnail", settings.supabase_previews_bucket, "wallpapers/wall-1/r-old/thumbnail.webp")
    priv_orig = _make_asset("original", settings.supabase_originals_bucket, "wallpapers/wall-1/original.webp")
    priv_2k = _make_asset("2k", settings.supabase_originals_bucket, "wallpapers/wall-1/2k.webp")

    record = _make_rights(status="verified")
    wallpaper = _make_wallpaper(
        is_active=True,
        rights_verified=True,
        is_featured=True,
        rights_records=[record],
        assets=[pub_preview, pub_thumb, priv_orig, priv_2k],
    )
    record.wallpaper_id = wallpaper.id

    deleted_objects = []
    deleted_db_rows = []

    class FakeSession:
        async def get(self, model, pk):
            return record if pk == record.id else None

        async def flush(self):
            pass

        async def scalar(self, _stmt):
            return wallpaper

        async def delete(self, obj):
            deleted_db_rows.append(obj)

        async def commit(self):
            pass

    async def fake_delete_image(*, object_path, bucket=None):
        deleted_objects.append((bucket, object_path))

    admin_user = SimpleNamespace(id=uuid4(), role="admin", is_active=True)

    app.dependency_overrides[get_db] = lambda: FakeSession()
    app.dependency_overrides[get_current_admin] = lambda: admin_user
    try:
        with patch("app.routers.admin.delete_image", side_effect=fake_delete_image):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch(
                    f"/api/admin/rights/{record.id}/review",
                    json={"status": "revoked", "review_notes": "Rights withdrawn by holder"},
                )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    payload = resp.json()["data"]
    assert payload["status"] == "revoked"
    assert payload["wallpaper_active"] is False
    assert payload["rights_verified"] is False
    assert set(payload["public_previews_removed"]) == {"preview", "thumbnail"}
    assert payload["storage_cleanup_pending"] is False

    assert wallpaper.is_active is False
    assert wallpaper.rights_verified is False
    assert wallpaper.is_featured is False

    # Public bucket objects deleted; private originals retained in DB and storage
    assert (settings.supabase_previews_bucket, "wallpapers/wall-1/r-old/preview.webp") in deleted_objects
    assert (settings.supabase_previews_bucket, "wallpapers/wall-1/r-old/thumbnail.webp") in deleted_objects
    assert len(deleted_objects) == 2
    assert set(a.variant for a in wallpaper.assets) == {"original", "2k"}
    assert set(a.variant for a in deleted_db_rows) == {"preview", "thumbnail"}


@pytest.mark.asyncio
async def test_review_rights_revocation_marks_cleanup_pending_if_storage_delete_fails():
    pub_preview = _make_asset("preview", settings.supabase_previews_bucket, "wallpapers/wall-2/preview.webp")
    priv_orig = _make_asset("original", settings.supabase_originals_bucket, "wallpapers/wall-2/original.webp")
    record = _make_rights(status="verified")
    wallpaper = _make_wallpaper(rights_records=[record], assets=[pub_preview, priv_orig])
    record.wallpaper_id = wallpaper.id

    class FakeSession:
        async def get(self, _model, pk):
            return record if pk == record.id else None

        async def flush(self):
            pass

        async def scalar(self, _stmt):
            return wallpaper

        async def delete(self, _obj):
            raise AssertionError("Should not delete DB asset row when storage delete fails")

        async def commit(self):
            pass

    admin_user = SimpleNamespace(id=uuid4(), role="admin", is_active=True)
    app.dependency_overrides[get_db] = lambda: FakeSession()
    app.dependency_overrides[get_current_admin] = lambda: admin_user
    try:
        with patch("app.routers.admin.delete_image", side_effect=StorageError("Transient Supabase outage")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.patch(
                    f"/api/admin/rights/{record.id}/review",
                    json={"status": "rejected", "review_notes": "Insufficient proof"},
                )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    payload = resp.json()["data"]
    assert payload["wallpaper_active"] is False
    assert payload["rights_verified"] is False
    assert payload["failed_preview_removals"] == ["preview"]
    assert payload["storage_cleanup_pending"] is True
    assert wallpaper.is_active is False
    assert wallpaper.storage_cleanup_pending is True
