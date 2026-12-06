"""Disposable PostgreSQL integration tests for Milestone 8 (rollback-isolated, zero committed mutations)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient
from PIL import Image
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import settings
from app.database import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.category import Category
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_rights import WallpaperRights
from app.routers import admin as admin_router
from app.routers import submissions as submissions_router
from app.routers import wallpapers as wallpapers_router
from app.services.mfa import encrypt_totp_secret, generate_totp_secret
from app.services.security import hash_password
from app.services.tokens import create_access_token


def _resolve_local_pg_url() -> str | None:
    explicit = os.environ.get("TEST_POSTGRES_URL", "").strip()
    if explicit:
        return explicit
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        val = str(dotenv_values(env_path).get("DATABASE_URL") or "").strip()
        if val and "test_user" not in val:
            return val
    return None


async def _open_rollback_pg_session():
    pg_url = _resolve_local_pg_url()
    if not pg_url:
        pytest.skip("Local PostgreSQL integration URL unavailable.")
    engine = create_async_engine(pg_url, echo=False)
    try:
        conn = await engine.connect()
    except Exception:
        await engine.dispose()
        pytest.skip("Local PostgreSQL server unreachable for integration check.")
    outer_tx = await conn.begin()
    session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    return engine, conn, outer_tx, session


def _make_png_bytes(width: int = 800, height: int = 450, color=(20, 90, 170)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pg_user(prefix: str, role: str, *, mfa: bool = True) -> User:
    suffix = uuid4().hex[:8]
    return User(
        id=uuid4(),
        username=f"{prefix}_{suffix}",
        email=f"{prefix}_{suffix}@m8-pg-test.example.com",
        password_hash=hash_password("M8-Pg-Integration-Pass-123!"),
        role=role,
        is_active=True,
        mfa_enabled=mfa,
        mfa_secret_encrypted=encrypt_totp_secret(generate_totp_secret()) if mfa else None,
        mfa_enrolled_at=datetime.now(timezone.utc) if mfa else None,
        token_version=1,
    )


def _bearer_for(user: User) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    token = create_access_token(
        subject=user.id,
        token_version=user.token_version,
        mfa_verified_at=now if user.mfa_enabled else None,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_m8_postgres_constraints_and_fk_on_delete_set_null():
    """Verify live PostgreSQL CHECK constraint and FK ON DELETE SET NULL inside an uncommitted rollback transaction."""
    engine, conn, outer_tx, session = await _open_rollback_pg_session()
    try:
        creator = _make_pg_user("pg_creator", "user", mfa=False)
        revoker = _make_pg_user("pg_revoker", "admin", mfa=True)
        cat = Category(
            id=uuid4(),
            slug=f"pg-cat-{uuid4().hex[:8]}",
            name="PG Constraint Test Category",
            is_active=True,
            sort_order=99,
        )
        session.add_all([creator, revoker, cat])
        await session.flush()

        # 1. Valid 'info_requested' state succeeds on real PostgreSQL
        wp = Wallpaper(
            id=uuid4(),
            public_id=f"wall-pg-{uuid4().hex[:10]}",
            title="PG Info Requested Wallpaper",
            anime_name="PG Test Series",
            category_id=cat.id,
            created_by=creator.id,
            width=1280,
            height=720,
            aspect_ratio="16:9",
            resolution_label="1080p",
            orientation="landscape",
            license_name="Custom Permission",
            attribution_text="Credit: Creator",
            is_active=False,
            submission_status="info_requested",
        )
        session.add(wp)
        await session.flush()

        rights = WallpaperRights(
            id=uuid4(),
            wallpaper_id=wp.id,
            rights_type="artwork",
            rights_holder_name="Creator",
            license_name="Custom Permission",
            status="revoked",
            revoked_by=revoker.id,
            revoked_at=datetime.now(timezone.utc),
            revocation_reason="Disputed claim",
        )
        session.add(rights)
        await session.commit()

        # 2. Invalid submission_status violates ck_wallpapers_valid_submission_status
        bad_wp = Wallpaper(
            id=uuid4(),
            public_id=f"wall-bad-{uuid4().hex[:10]}",
            title="Bad Status",
            anime_name="Bad",
            category_id=cat.id,
            created_by=creator.id,
            width=1280,
            height=720,
            aspect_ratio="16:9",
            resolution_label="1080p",
            orientation="landscape",
            license_name="Test",
            is_active=False,
            submission_status="bogus_state",
        )
        session.add(bad_wp)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

        # 3. Deleting revoker triggers fk_wallpaper_rights_revoked_by_users ON DELETE SET NULL
        await session.delete(revoker)
        await session.flush()
        await session.refresh(rights)
        assert rights.revoked_by is None
        assert rights.revocation_reason == "Disputed claim"
    finally:
        await session.close()
        await outer_tx.rollback()
        await conn.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_m8_end_to_end_http_lifecycle_against_postgresql_savepoint(monkeypatch):
    """Exercise submission -> request_info -> rights review -> approval -> public serialization -> revocation on PostgreSQL."""
    engine, conn, outer_tx, session = await _open_rollback_pg_session()
    stored_objects: dict[tuple[str, str], bytes] = {}

    async def _fake_upload(*, object_path: str, file_bytes: bytes, content_type: str, bucket: str, cache_control: str | None = None):
        stored_objects[(bucket, object_path)] = file_bytes

    async def _fake_download(*, object_path: str, bucket: str) -> bytes:
        return stored_objects[(bucket, object_path)]

    async def _fake_delete(*, object_path: str, bucket: str):
        stored_objects.pop((bucket, object_path), None)

    async def _fake_signed(*, bucket: str, object_path: str, expires_in: int = 120) -> str:
        return f"https://pg-test-signed.example/{bucket}/{object_path}?exp={expires_in}"

    monkeypatch.setattr(submissions_router, "upload_image", _fake_upload)
    monkeypatch.setattr(admin_router, "upload_image", _fake_upload)
    monkeypatch.setattr(admin_router, "download_image_bytes", _fake_download)
    monkeypatch.setattr(admin_router, "delete_image", _fake_delete)
    monkeypatch.setattr(admin_router, "create_signed_image_url", _fake_signed)
    monkeypatch.setattr(wallpapers_router, "create_signed_image_url", _fake_signed)

    try:
        creator = _make_pg_user("pg_sub", "user", mfa=False)
        other_user = _make_pg_user("pg_other", "user", mfa=False)
        support = _make_pg_user("pg_sup", "support", mfa=True)
        admin_user = _make_pg_user("pg_adm", "admin", mfa=True)
        cat = Category(
            id=uuid4(),
            slug=f"pg-e2e-{uuid4().hex[:8]}",
            name="PG E2E Category",
            is_active=True,
            sort_order=98,
        )
        session.add_all([creator, other_user, support, admin_user, cat])
        await session.commit()

        app.dependency_overrides[get_db] = lambda: session
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            # 1. Submit artwork as regular creator -> private staging bucket only
            png_bytes = _make_png_bytes(1600, 900)
            granted_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
            expires_iso = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
            sub_res = await client.post(
                "/api/submissions",
                headers=_bearer_for(creator),
                files={"file": ("art.png", png_bytes, "image/png")},
                data={
                    "title": "PostgreSQL E2E Artwork",
                    "anime_name": "Original Illustration",
                    "artist_name": "PG Artist",
                    "category_slug": cat.slug,
                    "license_name": "Original Creator License",
                    "license_url": "https://example.com/creator-license",
                    "source_url": "https://example.com/portfolio/piece",
                    "rights_holder_name": "PG Artist",
                    "evidence_summary": "",
                    "required_credit": "Illustrated by PG Artist",
                    "public_display_allowed": "true",
                    "downloads_allowed": "true",
                    "attribution_required": "true",
                    "territory_scope": "worldwide",
                    "granted_at": granted_iso,
                    "expires_at": expires_iso,
                },
            )
            assert sub_res.status_code == 201, sub_res.text
            public_id = sub_res.json()["data"]["public_id"]

            # Staged object exists only in private submission bucket; public detail route returns 404
            assert any(b == settings.supabase_submission_bucket for b, _ in stored_objects)
            assert (await client.get(f"/api/wallpapers/{public_id}")).status_code == 404

            # Submitter sees own submission; other user sees zero matching entries
            mine = await client.get("/api/submissions/me", headers=_bearer_for(creator))
            assert mine.status_code == 200
            mine_items = [x for x in mine.json()["data"] if x["wallpaper"]["public_id"] == public_id]
            assert len(mine_items) == 1
            assert mine_items[0]["rights_verified"] is False
            others = await client.get("/api/submissions/me", headers=_bearer_for(other_user))
            assert others.status_code == 200
            assert not any(x["wallpaper"]["public_id"] == public_id for x in others.json()["data"])

            # 2. Support inspects detail preview (200) and gets 403 on moderation (logged in admin_audit_logs)
            sup_detail = await client.get(f"/api/admin/submissions/{public_id}", headers=_bearer_for(support))
            assert sup_detail.status_code == 200
            sup_data = sup_detail.json()["data"]
            assert sup_data["admin_preview_url"].startswith("https://pg-test-signed.example/")
            rights_id = sup_data["rights_records"][0]["id"]
            assert (
                await client.patch(
                    f"/api/admin/submissions/{public_id}",
                    headers=_bearer_for(support),
                    json={"action": "approve", "reviewer_note": "Unauthorized"},
                )
            ).status_code == 403

            # 3. Admin puts submission on info_requested hold (remains hidden, staged asset kept)
            req_info = await client.patch(
                f"/api/admin/submissions/{public_id}",
                headers=_bearer_for(admin_user),
                json={"action": "request_info", "reviewer_note": "Attach signed confirmation ref"},
            )
            assert req_info.status_code == 200
            assert req_info.json()["data"]["submission_status"] == "info_requested"
            assert (await client.get(f"/api/wallpapers/{public_id}")).status_code == 404

            # 4. Rights verification rejects missing evidence even with source_url, then verifies with evidence_summary
            no_ev = await client.patch(
                f"/api/admin/rights/{rights_id}/review",
                headers=_bearer_for(admin_user),
                json={"status": "verified", "source_url": "https://example.com/portfolio/piece"},
            )
            assert no_ev.status_code == 422
            assert no_ev.json()["error"]["code"] == "RIGHTS_EVIDENCE_REQUIRED"

            verified = await client.patch(
                f"/api/admin/rights/{rights_id}/review",
                headers=_bearer_for(admin_user),
                json={
                    "status": "verified",
                    "public_display_allowed": True,
                    "downloads_allowed": True,
                    "evidence_summary": "Signed creator permission ticket #M8-PG-01",
                    "review_notes": "Verified against creator email thread",
                },
            )
            assert verified.status_code == 200

            # 5. Admin approves submission -> public detail + download work & private originals remain URL-null
            approved = await client.patch(
                f"/api/admin/submissions/{public_id}",
                headers=_bearer_for(admin_user),
                json={"action": "approve", "reviewer_note": "Approved after verification"},
            )
            assert approved.status_code == 200

            pub_detail = await client.get(f"/api/wallpapers/{public_id}")
            assert pub_detail.status_code == 200
            pub_wp = pub_detail.json()["data"]
            assert pub_wp["license_name"] == "Original Creator License"
            assert pub_wp["attribution_text"] is not None
            assert pub_wp["image_url"] is not None
            orig_assets = [a for a in pub_wp["assets"] if a["variant"] == "original"]
            assert orig_assets and orig_assets[0]["url"] is None

            dl_res = await client.post(f"/api/wallpapers/{public_id}/downloads?variant=original")
            assert dl_res.status_code == 200
            assert dl_res.json()["data"]["download_url"].startswith("https://pg-test-signed.example/")

            # 6. Admin revokes rights -> wallpaper immediately hidden (404), previews deleted, audit trail complete
            rev = await client.patch(
                f"/api/admin/rights/{rights_id}/review",
                headers=_bearer_for(admin_user),
                json={
                    "status": "revoked",
                    "public_display_allowed": False,
                    "revocation_reason": "Creator withdrawal request",
                    "review_notes": "Revoked immediately",
                },
            )
            assert rev.status_code == 200
            assert rev.json()["data"]["wallpaper_active"] is False
            assert (await client.get(f"/api/wallpapers/{public_id}")).status_code == 404
            assert (await client.post(f"/api/wallpapers/{public_id}/downloads?variant=original")).status_code == 404

            # 7. Admin detail shows complete PostgreSQL governance audit history
            final_detail = await client.get(f"/api/admin/submissions/{public_id}", headers=_bearer_for(admin_user))
            assert final_detail.status_code == 200
            actions = {entry["action"] for entry in final_detail.json()["data"]["audit_history"]}
            assert {"submission.info_requested", "rights.verified", "submission.approved", "rights.revoked"} <= actions
    finally:
        app.dependency_overrides.clear()
        await session.close()
        await outer_tx.rollback()
        await conn.close()
        await engine.dispose()
