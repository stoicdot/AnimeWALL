"""Regression tests for P1.4 Step 3: pending test submission rejection & staged storage cleanup."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import settings
from app.database import get_db
from app.dependencies import get_current_admin
from app.main import app
from app.services.rights import is_wallpaper_publicly_displayable
from app.services.storage import StorageError


class _TransactionalDummySession:
    """In-memory transactional session tracking adds/deletes/commits/rollbacks safely."""

    def __init__(self, *, scalar_obj=None, fail_commit_on: int | None = None):
        self.scalar_obj = scalar_obj
        self.fail_commit_on = fail_commit_on
        self.deleted = []
        self.commits = 0
        self.rollbacks = 0
        self._snapshot = None
        if scalar_obj is not None:
            self._take_snapshot()

    def _take_snapshot(self):
        wp = self.scalar_obj
        self._snapshot = {
            "submission_status": wp.submission_status,
            "is_active": wp.is_active,
            "is_featured": wp.is_featured,
            "rights_verified": wp.rights_verified,
            "moderated_by": wp.moderated_by,
            "moderated_at": wp.moderated_at,
            "moderation_notes": wp.moderation_notes,
            "storage_cleanup_pending": wp.storage_cleanup_pending,
            "rights": [
                (r.status, r.reviewed_by, r.reviewed_at, r.review_notes)
                for r in wp.rights_records
            ],
            "assets": list(wp.assets),
        }

    async def scalar(self, _stmt):
        return self.scalar_obj

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        self.commits += 1
        if self.fail_commit_on is not None and self.commits == self.fail_commit_on:
            raise RuntimeError("Simulated DB commit failure")
        if self.scalar_obj is not None:
            self._take_snapshot()

    async def rollback(self):
        self.rollbacks += 1
        if self.scalar_obj is not None and self._snapshot is not None:
            wp = self.scalar_obj
            wp.submission_status = self._snapshot["submission_status"]
            wp.is_active = self._snapshot["is_active"]
            wp.is_featured = self._snapshot["is_featured"]
            wp.rights_verified = self._snapshot["rights_verified"]
            wp.moderated_by = self._snapshot["moderated_by"]
            wp.moderated_at = self._snapshot["moderated_at"]
            wp.moderation_notes = self._snapshot["moderation_notes"]
            wp.storage_cleanup_pending = self._snapshot["storage_cleanup_pending"]
            for record, saved in zip(wp.rights_records, self._snapshot["rights"]):
                (
                    record.status,
                    record.reviewed_by,
                    record.reviewed_at,
                    record.review_notes,
                ) = saved
            wp.assets = list(self._snapshot["assets"])


def _make_admin() -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), username="stoicdot", role="admin", is_active=True)


def _make_pending_submission(
    *,
    public_id: str,
    with_staged_original: bool = True,
    with_pending_rights: bool = True,
    with_unrelated_preview: bool = False,
) -> SimpleNamespace:
    wid = uuid4()
    category = SimpleNamespace(id=uuid4(), slug="nature", name="Nature", is_active=True)
    assets = []
    if with_staged_original:
        assets.append(
            SimpleNamespace(
                id=uuid4(),
                wallpaper_id=wid,
                variant="original",
                bucket=settings.supabase_submission_bucket,
                object_path=f"{uuid4()}/{public_id}/original.webp",
                width=1366,
                height=768,
                content_type="image/webp",
                size_bytes=50950,
                checksum_sha256="b" * 64,
            )
        )
    if with_unrelated_preview:
        assets.append(
            SimpleNamespace(
                id=uuid4(),
                wallpaper_id=wid,
                variant="preview",
                bucket=settings.supabase_previews_bucket,
                object_path=f"wallpapers/{public_id}/preview.webp",
                width=1366,
                height=768,
                content_type="image/webp",
                size_bytes=12345,
                checksum_sha256="c" * 64,
            )
        )
    rights = []
    if with_pending_rights:
        rights.append(
            SimpleNamespace(
                id=uuid4(),
                wallpaper_id=wid,
                rights_type="artwork",
                rights_holder_name="Original creator",
                license_name="Creator permission – AnimeWall test",
                status="pending",
                public_display_allowed=True,
                downloads_allowed=True,
                commercial_use_allowed=True,
                modifications_allowed=False,
                attribution_required=False,
                required_credit=None,
                territory_scope="worldwide",
                granted_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
                expires_at=None,
                review_notes=None,
                reviewed_by=None,
                reviewed_at=None,
            )
        )
    return SimpleNamespace(
        id=wid,
        public_id=public_id,
        title="AnimeWall Test Artwork",
        anime_name="Original Artwork",
        category_id=category.id,
        category=category,
        submission_status="pending",
        is_active=False,
        is_featured=False,
        rights_verified=False,
        deleted_at=None,
        moderated_by=None,
        moderated_at=None,
        moderation_notes=None,
        storage_cleanup_pending=False,
        assets=assets,
        rights_records=rights,
    )


@pytest.mark.asyncio
async def test_reject_submission_cleans_staged_object_updates_pending_rights_and_preserves_unrelated_records():
    admin = _make_admin()
    submission = _make_pending_submission(
        public_id="wall-35b9fbc4b2e34532a581abbbe16d8caf",
        with_staged_original=True,
        with_pending_rights=True,
        with_unrelated_preview=True,
    )
    staged_asset = submission.assets[0]
    unrelated_preview = submission.assets[1]
    rights_record = submission.rights_records[0]

    # Unrelated user engagement and catalog records must remain completely untouched.
    unrelated_favorite = SimpleNamespace(id=uuid4(), wallpaper_id=uuid4(), user_id=uuid4())
    unrelated_download = SimpleNamespace(id=uuid4(), wallpaper_id=uuid4(), variant="original")
    unrelated_collection = SimpleNamespace(slug="mvp-test-collection", is_active=False)

    db = _TransactionalDummySession(scalar_obj=submission)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        with patch("app.routers.admin.delete_image", new_callable=AsyncMock) as mock_delete:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
                res = await client.patch(
                    f"/api/admin/submissions/{submission.public_id}",
                    json={"action": "reject", "reviewer_note": "Archive pre-beta test submission"},
                )
    finally:
        app.dependency_overrides.clear()

    assert res.status_code == 200
    payload = res.json()["data"]
    assert payload["public_id"] == submission.public_id
    assert payload["submission_status"] == "rejected"
    assert payload["staged_assets_removed"] == 1
    assert payload["storage_cleanup_pending"] is False

    # Wallpaper state & public visibility blocked
    assert submission.submission_status == "rejected"
    assert submission.is_active is False
    assert submission.is_featured is False
    assert submission.rights_verified is False
    assert submission.moderated_by == admin.id
    assert submission.moderation_notes == "Archive pre-beta test submission"
    assert is_wallpaper_publicly_displayable(submission) is False

    # Rights status consistency
    assert rights_record.status == "rejected"
    assert rights_record.reviewed_by == admin.id
    assert rights_record.reviewed_at is not None
    assert rights_record.review_notes == "Archive pre-beta test submission"

    # Only staged object in submission bucket was deleted; unrelated asset preserved
    mock_delete.assert_awaited_once_with(
        object_path=staged_asset.object_path,
        bucket=settings.supabase_submission_bucket,
    )
    assert db.deleted == [staged_asset]
    assert unrelated_preview in submission.assets
    assert unrelated_favorite.user_id is not None
    assert unrelated_download.variant == "original"
    assert unrelated_collection.is_active is False


@pytest.mark.asyncio
async def test_reject_submission_without_assets_or_rights_and_blocks_remoderation():
    admin = _make_admin()
    empty_submission = _make_pending_submission(
        public_id="wall-b0ec7adb6f5343f1bf2f5b60727f0e51",
        with_staged_original=False,
        with_pending_rights=False,
    )
    db = _TransactionalDummySession(scalar_obj=empty_submission)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        with patch("app.routers.admin.delete_image", new_callable=AsyncMock) as mock_delete:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
                first = await client.patch(
                    f"/api/admin/submissions/{empty_submission.public_id}",
                    json={"action": "reject", "reviewer_note": "Archive empty test submission"},
                )
                second = await client.patch(
                    f"/api/admin/submissions/{empty_submission.public_id}",
                    json={"action": "approve"},
                )
    finally:
        app.dependency_overrides.clear()

    assert first.status_code == 200
    assert first.json()["data"]["submission_status"] == "rejected"
    assert first.json()["data"]["staged_assets_removed"] == 0
    assert empty_submission.is_active is False
    assert is_wallpaper_publicly_displayable(empty_submission) is False
    mock_delete.assert_not_awaited()

    assert second.status_code == 409
    assert second.json()["error"]["code"] == "SUBMISSION_ALREADY_REVIEWED"


@pytest.mark.asyncio
async def test_reject_submission_db_rollback_preserves_pending_state_and_skips_storage_delete():
    admin = _make_admin()
    submission = _make_pending_submission(
        public_id="wall-35b9fbc4b2e34532a581abbbe16d8caf",
        with_staged_original=True,
        with_pending_rights=True,
    )
    rights_record = submission.rights_records[0]
    db = _TransactionalDummySession(scalar_obj=submission, fail_commit_on=1)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        with patch("app.routers.admin.delete_image", new_callable=AsyncMock) as mock_delete:
            transport = ASGITransport(app=app, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                res = await client.patch(
                    f"/api/admin/submissions/{submission.public_id}",
                    json={"action": "reject", "reviewer_note": "Trigger DB failure"},
                )
    finally:
        app.dependency_overrides.clear()

    assert res.status_code == 500
    assert db.rollbacks == 1
    assert submission.submission_status == "pending"
    assert submission.is_active is False
    assert rights_record.status == "pending"
    assert len(submission.assets) == 1
    mock_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_reject_submission_storage_failure_marks_cleanup_pending_for_retry():
    admin = _make_admin()
    submission = _make_pending_submission(
        public_id="wall-35b9fbc4b2e34532a581abbbe16d8caf",
        with_staged_original=True,
        with_pending_rights=True,
    )
    staged_asset = submission.assets[0]
    db = _TransactionalDummySession(scalar_obj=submission)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_admin] = lambda: admin
    try:
        with patch(
            "app.routers.admin.delete_image",
            new_callable=AsyncMock,
            side_effect=StorageError("Temporary storage timeout"),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
                reject_res = await client.patch(
                    f"/api/admin/submissions/{submission.public_id}",
                    json={"action": "reject", "reviewer_note": "Cleanup retry test"},
                )

        assert reject_res.status_code == 200
        assert reject_res.json()["data"]["submission_status"] == "rejected"
        assert reject_res.json()["data"]["storage_cleanup_pending"] is True
        assert submission.storage_cleanup_pending is True
        assert staged_asset in submission.assets

        # Idempotent retry clears staged object and pending flag once storage recovers.
        with patch("app.routers.admin.delete_image", new_callable=AsyncMock) as retry_delete:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
                retry_res = await client.post(
                    f"/api/admin/wallpapers/{submission.public_id}/cleanup-storage"
                )
    finally:
        app.dependency_overrides.clear()

    assert retry_res.status_code == 200
    assert retry_res.json()["data"]["storage_cleanup_pending"] is False
    assert retry_res.json()["data"]["removed"] is True
    assert submission.storage_cleanup_pending is False
    assert db.deleted == [staged_asset]
    retry_delete.assert_awaited_once_with(
        object_path=staged_asset.object_path,
        bucket=settings.supabase_submission_bucket,
    )


@pytest.mark.asyncio
async def test_rejected_submission_remains_blocked_on_public_detail_and_download_routes():
    class _EmptyPublicSession:
        async def scalar(self, _stmt):
            return None

    app.dependency_overrides[get_db] = lambda: _EmptyPublicSession()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            detail = await client.get("/api/wallpapers/wall-35b9fbc4b2e34532a581abbbe16d8caf")
            dl = await client.post("/api/wallpapers/wall-35b9fbc4b2e34532a581abbbe16d8caf/downloads")
    finally:
        app.dependency_overrides.clear()

    assert detail.status_code == 404
    assert detail.json()["error"]["code"] == "WALLPAPER_NOT_FOUND"
    assert dl.status_code == 404
    assert dl.json()["error"]["code"] == "WALLPAPER_NOT_FOUND"
