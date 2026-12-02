"""Regression tests for P1.1: Image Processing Optimization & Checksum Accuracy."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from PIL import Image
import pytest

from app.core.config import settings
from app.database import get_db
from app.dependencies import get_current_admin, get_current_user
from app.main import app
from app.models.wallpaper_asset import WallpaperAsset
from app.schemas.wallpaper import ModerationRequest
from app.routers.admin import _ensure_public_previews_from_original, moderate_submission
from app.services.image_validation import (
    make_sanitized_original,
    make_sanitized_variants,
)
from app.services.storage import StorageError


def _make_image_bytes(
    image_format: str = "PNG",
    size: tuple[int, int] = (3000, 1600),
    *,
    exif_bytes: bytes | None = None,
) -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", size, color=(42, 128, 210))
    save_kwargs = {"format": image_format}
    if exif_bytes is not None:
        save_kwargs["exif"] = exif_bytes
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def _make_rights(**overrides):
    data = {
        "rights_type": "artwork",
        "rights_holder_name": "Creator",
        "license_name": "Verified Written License",
        "status": "verified",
        "public_display_allowed": True,
        "downloads_allowed": True,
        "commercial_use_allowed": False,
        "modifications_allowed": False,
        "attribution_required": False,
        "required_credit": None,
        "territory_scope": "worldwide",
        "granted_at": datetime(2026, 11, 20, tzinfo=timezone.utc),
        "expires_at": None,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


class _DummySession:
    def __init__(self, *, scalar_obj=None, fail_commit: bool = False):
        self.scalar_obj = scalar_obj
        self.fail_commit = fail_commit
        self.added = []
        self.commits = 0
        self.rollbacks = 0

    async def scalar(self, _stmt):
        return self.scalar_obj

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("Simulated DB commit failure")

    async def rollback(self):
        self.rollbacks += 1


@pytest.mark.asyncio
async def test_submission_encodes_only_sanitized_original_and_stores_exact_checksum():
    user = SimpleNamespace(id=uuid4(), username="creator1", role="user", is_active=True)
    category = SimpleNamespace(id=uuid4(), slug="minimalist", is_active=True)
    session = _DummySession(scalar_obj=category)

    async def _db_override():
        yield session

    app.dependency_overrides[get_db] = _db_override
    app.dependency_overrides[get_current_user] = lambda: user

    png_bytes = _make_image_bytes("PNG", (1200, 800))
    uploaded_calls: list[dict] = []

    async def _fake_upload(**kwargs):
        uploaded_calls.append(kwargs)
        return kwargs["object_path"]

    try:
        with (
            patch("app.routers.submissions.make_sanitized_original", wraps=make_sanitized_original) as spy_orig,
            patch("app.routers.submissions.upload_image", side_effect=_fake_upload),
            patch("app.services.image_validation.make_sanitized_variants") as spy_variants,
        ):
            async with AsyncClient(transport=ASGITransport(app=app, client=("198.51.100.12", 5000)), base_url="http://test") as client:
                resp = await client.post(
                    "/api/submissions",
                    data={
                        "title": "Single Encode Artwork",
                        "anime_name": "Original Series",
                        "license_name": "Original Creator License",
                        "category_slug": "minimalist",
                    },
                    files={"file": ("art.png", png_bytes, "image/png")},
                )

        assert resp.status_code == 201
        assert spy_orig.call_count == 1
        assert spy_variants.call_count == 0
        assert len(uploaded_calls) == 1

        staged = uploaded_calls[0]
        assert staged["bucket"] == settings.supabase_submission_bucket
        assert staged["content_type"] == "image/webp"

        staged_assets = [obj for obj in session.added if isinstance(obj, WallpaperAsset)]
        assert len(staged_assets) == 1
        asset = staged_assets[0]
        assert asset.variant == "original"
        assert asset.width == 1200
        assert asset.height == 800
        assert asset.size_bytes == len(staged["file_bytes"])
        assert asset.checksum_sha256 == hashlib.sha256(staged["file_bytes"]).hexdigest()
    finally:
        app.dependency_overrides.clear()


def test_make_sanitized_variants_reuses_clean_webp_and_deduplicates_identical_bounds():
    raw_png = _make_image_bytes("PNG", (1600, 900))
    staged_webp, w, h, mime = make_sanitized_original(raw_png)
    assert (w, h, mime) == (1600, 900, "image/webp")

    save_calls: list[tuple[int, int]] = []
    real_save = Image.Image.save

    def _counting_save(self, fp, *args, **kwargs):
        save_calls.append(self.size)
        return real_save(self, fp, *args, **kwargs)

    with patch.object(Image.Image, "save", _counting_save):
        promoted = make_sanitized_variants(staged_webp, reuse_clean_webp_original=True)

    # Original bytes reused verbatim (0 lossy re-encodes); 1600x900 encodes once for 2k/1080p/mobile/preview + once for 640x360 thumbnail.
    assert promoted["original"][0] is staged_webp
    assert promoted["original"][1:3] == (1600, 900)
    assert promoted["1080p"][0] == promoted["preview"][0]
    assert len(save_calls) == 2

    # Metadata-bearing input is still re-encoded cleanly to strip EXIF.
    exif = Image.Exif()
    exif[0x010F] = "CameraMake"
    dirty_jpeg = _make_image_bytes("JPEG", (1200, 800), exif_bytes=exif.tobytes())
    cleaned = make_sanitized_variants(dirty_jpeg, reuse_clean_webp_original=True)
    assert cleaned["original"][0] != dirty_jpeg
    with Image.open(BytesIO(cleaned["original"][0])) as out_img:
        assert out_img.format == "WEBP"
        assert "exif" not in out_img.info


@pytest.mark.asyncio
async def test_admin_promotion_populates_exact_dimensions_sizes_and_sha256_on_all_assets():
    raw_png = _make_image_bytes("PNG", (3000, 1600))
    staged_webp, w, h, ct = make_sanitized_original(raw_png)
    staged_sha = hashlib.sha256(staged_webp).hexdigest()

    admin_user = SimpleNamespace(id=uuid4(), role="admin")
    staging_path = f"{uuid4()}/wall-p11/original.webp"
    staged_asset = WallpaperAsset(
        variant="original",
        bucket=settings.supabase_submission_bucket,
        object_path=staging_path,
        width=w,
        height=h,
        content_type=ct,
        size_bytes=len(staged_webp),
        checksum_sha256=staged_sha,
    )
    wallpaper = SimpleNamespace(
        id=uuid4(),
        public_id="wall-p11-exact",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        deleted_at=None,
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        assets=[staged_asset],
        rights_records=[_make_rights()],
    )
    session = _DummySession()

    stored_objects: dict[tuple[str, str], bytes] = {}
    deleted_objects: list[tuple[str, str]] = []

    async def _fake_upload(**kwargs):
        stored_objects[(kwargs["bucket"], kwargs["object_path"])] = kwargs["file_bytes"]
        return kwargs["object_path"]

    async def _fake_delete(**kwargs):
        deleted_objects.append((kwargs["bucket"], kwargs["object_path"]))

    save_sizes: list[tuple[int, int]] = []
    real_save = Image.Image.save

    def _spy_save(self, fp, *args, **kwargs):
        save_sizes.append(self.size)
        return real_save(self, fp, *args, **kwargs)

    with (
        patch("app.routers.admin._get_wallpaper_for_admin", AsyncMock(return_value=wallpaper)),
        patch("app.routers.admin.download_image_bytes", AsyncMock(return_value=staged_webp)),
        patch("app.routers.admin.upload_image", side_effect=_fake_upload),
        patch("app.routers.admin.delete_image", side_effect=_fake_delete),
        patch.object(Image.Image, "save", _spy_save),
    ):
        res = await moderate_submission(
            public_id=wallpaper.public_id,
            payload=ModerationRequest(action="approve", reviewer_note="Verified P1.1"),
            session=session,
            admin=admin_user,
        )

    assert (3000, 1600) not in save_sizes  # sanitized original was reused, not lossy re-encoded
    assert len(save_sizes) == 3  # 2k (2560x1365), 1080p/mobile/preview shared (1920x1024), thumbnail (640x341)

    assert res.data["submission_status"] == "approved"
    assert len(wallpaper.assets) == 6
    assert (settings.supabase_submission_bucket, staging_path) not in stored_objects
    assert deleted_objects == [(settings.supabase_submission_bucket, staging_path)]

    # Original kept staged WebP bytes without lossy recompression
    assert stored_objects[(staged_asset.bucket, staged_asset.object_path)] == staged_webp

    expected_variants = {"original", "2k", "1080p", "mobile", "preview", "thumbnail"}
    assert {asset.variant for asset in wallpaper.assets} == expected_variants

    for asset in wallpaper.assets:
        uploaded_bytes = stored_objects[(asset.bucket, asset.object_path)]
        assert asset.size_bytes == len(uploaded_bytes)
        assert asset.checksum_sha256 == hashlib.sha256(uploaded_bytes).hexdigest()
        with Image.open(BytesIO(uploaded_bytes)) as img:
            assert img.format == "WEBP"
            assert img.size == (asset.width, asset.height)

    by_variant = {asset.variant: asset for asset in wallpaper.assets}
    assert (by_variant["original"].width, by_variant["original"].height) == (3000, 1600)
    assert (by_variant["2k"].width, by_variant["2k"].height) == (2560, 1365)
    assert (by_variant["1080p"].width, by_variant["1080p"].height) == (1920, 1024)
    assert (by_variant["mobile"].width, by_variant["mobile"].height) == (1920, 1024)
    assert (by_variant["preview"].width, by_variant["preview"].height) == (1920, 1024)
    assert (by_variant["thumbnail"].width, by_variant["thumbnail"].height) == (640, 341)


@pytest.mark.asyncio
async def test_promotion_updates_stale_sha256_when_source_was_non_webp():
    raw_png = _make_image_bytes("PNG", (800, 600))
    stale_sha = hashlib.sha256(raw_png).hexdigest()

    admin_user = SimpleNamespace(id=uuid4(), role="admin")
    source_asset = WallpaperAsset(
        variant="original",
        bucket=settings.supabase_submission_bucket,
        object_path=f"{uuid4()}/wall-legacy/original.png",
        width=800,
        height=600,
        content_type="image/png",
        size_bytes=len(raw_png),
        checksum_sha256=stale_sha,
    )
    wallpaper = SimpleNamespace(
        id=uuid4(),
        public_id="wall-legacy",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        deleted_at=None,
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        assets=[source_asset],
        rights_records=[_make_rights()],
    )
    stored: dict[tuple[str, str], bytes] = {}

    async def _fake_upload(**kwargs):
        stored[(kwargs["bucket"], kwargs["object_path"])] = kwargs["file_bytes"]
        return kwargs["object_path"]

    with (
        patch("app.routers.admin._get_wallpaper_for_admin", AsyncMock(return_value=wallpaper)),
        patch("app.routers.admin.download_image_bytes", AsyncMock(return_value=raw_png)),
        patch("app.routers.admin.upload_image", side_effect=_fake_upload),
        patch("app.routers.admin.delete_image", AsyncMock()),
    ):
        await moderate_submission(
            public_id=wallpaper.public_id,
            payload=ModerationRequest(action="approve"),
            session=_DummySession(),
            admin=admin_user,
        )

    final_orig_bytes = stored[(source_asset.bucket, source_asset.object_path)]
    assert final_orig_bytes != raw_png
    assert source_asset.content_type == "image/webp"
    assert source_asset.size_bytes == len(final_orig_bytes)
    assert source_asset.checksum_sha256 == hashlib.sha256(final_orig_bytes).hexdigest()
    assert source_asset.checksum_sha256 != stale_sha


@pytest.mark.asyncio
async def test_ensure_public_previews_generates_only_missing_previews_with_checksums():
    raw_png = _make_image_bytes("PNG", (1200, 900))
    staged_webp, w, h, ct = make_sanitized_original(raw_png)

    orig_asset = WallpaperAsset(
        variant="original",
        bucket=settings.supabase_originals_bucket,
        object_path="wallpapers/wall-repub/original.webp",
        width=w,
        height=h,
        content_type=ct,
        size_bytes=len(staged_webp),
        checksum_sha256=hashlib.sha256(staged_webp).hexdigest(),
    )
    wallpaper = SimpleNamespace(public_id="wall-repub", assets=[orig_asset])
    stored: dict[tuple[str, str], bytes] = {}

    async def _fake_upload(**kwargs):
        stored[(kwargs["bucket"], kwargs["object_path"])] = kwargs["file_bytes"]
        return kwargs["object_path"]

    with (
        patch("app.routers.admin.download_image_bytes", AsyncMock(return_value=staged_webp)),
        patch("app.routers.admin.make_sanitized_variants", wraps=make_sanitized_variants) as spy_variants,
        patch("app.routers.admin.upload_image", side_effect=_fake_upload),
    ):
        uploaded = await _ensure_public_previews_from_original(wallpaper)

    assert len(uploaded) == 2
    assert tuple(spy_variants.call_args.kwargs["variants"]) == ("preview", "thumbnail")
    new_previews = [a for a in wallpaper.assets if a.variant in {"preview", "thumbnail"}]
    assert len(new_previews) == 2
    for asset in new_previews:
        data = stored[(asset.bucket, asset.object_path)]
        assert asset.size_bytes == len(data)
        assert asset.checksum_sha256 == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("fail_index", "fail_variant"),
    [
        (0, "original"),
        (1, "2k"),
        (2, "1080p"),
        (3, "mobile"),
        (4, "preview"),
        (5, "thumbnail"),
    ],
)
@pytest.mark.asyncio
async def test_promotion_cleanup_on_upload_failure_at_every_stage(fail_index, fail_variant):
    raw_png = _make_image_bytes("PNG", (1000, 750))
    staged_webp, w, h, ct = make_sanitized_original(raw_png)
    staged_sha = hashlib.sha256(staged_webp).hexdigest()
    staging_path = f"{uuid4()}/wall-fail-{fail_variant}/original.webp"

    source = WallpaperAsset(
        variant="original",
        bucket=settings.supabase_submission_bucket,
        object_path=staging_path,
        width=w,
        height=h,
        content_type=ct,
        size_bytes=len(staged_webp),
        checksum_sha256=staged_sha,
    )
    wallpaper = SimpleNamespace(
        id=uuid4(),
        public_id=f"wall-fail-{fail_variant}",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        deleted_at=None,
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        assets=[source],
        rights_records=[_make_rights()],
    )

    uploaded: list[tuple[str, str]] = []
    deleted: list[tuple[str, str]] = []
    attempted: list[str] = []

    async def _fail_at_stage(**kwargs):
        attempted.append(kwargs["object_path"])
        if len(attempted) - 1 == fail_index:
            assert fail_variant in kwargs["object_path"]
            raise StorageError(f"Simulated upload failure on {fail_variant}")
        uploaded.append((kwargs["bucket"], kwargs["object_path"]))
        return kwargs["object_path"]

    async def _record_delete(**kwargs):
        deleted.append((kwargs["bucket"], kwargs["object_path"]))

    with (
        patch("app.routers.admin._get_wallpaper_for_admin", AsyncMock(return_value=wallpaper)),
        patch("app.routers.admin.download_image_bytes", AsyncMock(return_value=staged_webp)),
        patch("app.routers.admin.upload_image", side_effect=_fail_at_stage),
        patch("app.routers.admin.delete_image", side_effect=_record_delete),
    ):
        with pytest.raises(Exception) as exc_info:
            await moderate_submission(
                public_id=wallpaper.public_id,
                payload=ModerationRequest(action="approve"),
                session=_DummySession(),
                admin=SimpleNamespace(id=uuid4(), role="admin"),
            )

    assert exc_info.value.status_code == 503
    assert len(uploaded) == fail_index
    assert deleted == list(reversed(uploaded))
    assert (settings.supabase_submission_bucket, staging_path) not in deleted
    assert source.bucket == settings.supabase_submission_bucket
    assert source.object_path == staging_path
    assert source.size_bytes == len(staged_webp)
    assert source.checksum_sha256 == staged_sha
    assert wallpaper.submission_status == "pending"
    assert wallpaper.is_active is False
    assert wallpaper.rights_verified is False
    assert len(wallpaper.assets) == 1


@pytest.mark.asyncio
async def test_promotion_cleanup_on_db_commit_failure_after_all_uploads():
    raw_png = _make_image_bytes("PNG", (1000, 750))
    staged_webp, w, h, ct = make_sanitized_original(raw_png)
    staged_sha = hashlib.sha256(staged_webp).hexdigest()
    staging_path = f"{uuid4()}/wall-fail-db/original.webp"

    source = WallpaperAsset(
        variant="original",
        bucket=settings.supabase_submission_bucket,
        object_path=staging_path,
        width=w,
        height=h,
        content_type=ct,
        size_bytes=len(staged_webp),
        checksum_sha256=staged_sha,
    )
    wallpaper = SimpleNamespace(
        id=uuid4(),
        public_id="wall-fail-db",
        submission_status="pending",
        is_active=False,
        rights_verified=False,
        deleted_at=None,
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        assets=[source],
        rights_records=[_make_rights()],
    )
    uploaded: list[tuple[str, str]] = []
    deleted: list[tuple[str, str]] = []
    failing_db = _DummySession(fail_commit=True)

    async def _ok_upload(**kwargs):
        uploaded.append((kwargs["bucket"], kwargs["object_path"]))
        return kwargs["object_path"]

    async def _record_delete(**kwargs):
        deleted.append((kwargs["bucket"], kwargs["object_path"]))

    with (
        patch("app.routers.admin._get_wallpaper_for_admin", AsyncMock(return_value=wallpaper)),
        patch("app.routers.admin.download_image_bytes", AsyncMock(return_value=staged_webp)),
        patch("app.routers.admin.upload_image", side_effect=_ok_upload),
        patch("app.routers.admin.delete_image", side_effect=_record_delete),
    ):
        with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
            await moderate_submission(
                public_id=wallpaper.public_id,
                payload=ModerationRequest(action="approve"),
                session=failing_db,
                admin=SimpleNamespace(id=uuid4(), role="admin"),
            )
    assert failing_db.rollbacks == 1
    assert len(uploaded) == 6
    assert deleted == list(reversed(uploaded))
    assert (settings.supabase_submission_bucket, staging_path) not in deleted
