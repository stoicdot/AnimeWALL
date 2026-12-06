"""Milestone 8 regression tests: verified artwork catalog, rights governance, moderation workflow, storage isolation, RBAC, and frontend integration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from PIL import Image
from pydantic import ValidationError
import pytest

from app.core.config import settings
from app.core.exceptions import APIError
from app.database import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.category import Category
from app.models.rbac import UserPermissionOverride
from app.models.user import User
from app.models.wallpaper import Wallpaper
from app.models.wallpaper_asset import WallpaperAsset
from app.models.wallpaper_rights import WallpaperRights
from app.routers import admin as admin_router
from app.routers import submissions as submissions_router
from app.routers import wallpapers as wallpapers_router
from app.schemas.wallpaper import ModerationRequest, RightsRecordCreate, RightsReviewRequest
from app.services.mfa import encrypt_totp_secret, generate_totp_secret
from app.services.rights import is_wallpaper_publicly_displayable, summarize_rights_expiry
from app.services.security import hash_password
from app.services.serializers import wallpaper_to_read
from app.services.tokens import create_access_token


def _make_png_bytes(width: int = 800, height: int = 450, color=(40, 120, 200)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_user(username: str, role: str, *, mfa: bool = True) -> User:
    return User(
        id=uuid4(),
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password("M8-Governance-Test-Pass-123!"),
        role=role,
        is_active=True,
        mfa_enabled=mfa,
        mfa_secret_encrypted=encrypt_totp_secret(generate_totp_secret()) if mfa else None,
        mfa_enrolled_at=datetime.now(timezone.utc) if mfa else None,
        token_version=1,
    )


def _staff_token(user: User, *, mfa_verified: bool = True) -> str:
    now = datetime.now(timezone.utc)
    return create_access_token(
        subject=user.id,
        token_version=user.token_version,
        mfa_verified_at=now if mfa_verified else None,
    )


def _make_wallpaper_with_rights(
    *,
    submission_status: str = "pending",
    is_active: bool = False,
    rights_status: str = "pending",
    evidence_path: str | None = None,
    evidence_summary: str | None = None,
    granted_at: datetime | None = None,
    expires_at: datetime | None = None,
    required_credit: str | None = "Artist Credit",
    downloads_allowed: bool = True,
) -> tuple[Wallpaper, WallpaperRights]:
    wp_id = uuid4()
    rights = WallpaperRights(
        id=uuid4(),
        wallpaper_id=wp_id,
        rights_type="artwork",
        rights_holder_name="Creator Studio",
        license_name="Original Creator License",
        source_url="https://example.com/original-source",
        permission_evidence_path=evidence_path,
        evidence_summary=evidence_summary,
        public_display_allowed=(rights_status == "verified"),
        downloads_allowed=downloads_allowed,
        commercial_use_allowed=False,
        modifications_allowed=False,
        attribution_required=True,
        required_credit=required_credit,
        territory_scope="worldwide",
        granted_at=granted_at,
        expires_at=expires_at,
        status=rights_status,
        created_at=datetime.now(timezone.utc),
    )
    wp = Wallpaper(
        id=wp_id,
        public_id=f"wall-{uuid4().hex[:12]}",
        title="Governance Test Piece",
        description="Verified test description",
        anime_name="Original Work",
        artist_name="Creator Studio",
        category_id=uuid4(),
        category=Category(id=uuid4(), name="Original", slug="original"),
        width=1920,
        height=1080,
        aspect_ratio="16:9",
        resolution_label="1080p",
        orientation="landscape",
        license_name="Original Creator License",
        license_url="https://example.com/license",
        attribution_text="Credit: Creator Studio",
        source_url="https://example.com/original-source",
        is_featured=False,
        download_count=0,
        favorite_count=0,
        view_count=0,
        is_active=is_active,
        submission_status=submission_status,
        rights_records=[rights],
        assets=[],
        tags=["anime"],
        colors=["#112233"],
        created_at=datetime.now(timezone.utc),
    )
    return wp, rights


class _GovernanceSession:
    """Async session test double recording AdminAuditLog entries and supporting commit/rollback."""

    def __init__(self, *, wallpaper: Wallpaper | None = None, rights: WallpaperRights | None = None, expired_list=None):
        self.wallpaper = wallpaper
        self.rights = rights
        self.expired_list = list(expired_list or [])
        self.added: list[object] = []
        self.audit_logs: list[AdminAuditLog] = []
        self.committed = 0
        self.rolled_back = 0

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, AdminAuditLog):
            self.audit_logs.append(obj)

    async def get(self, model, pk):
        if model is WallpaperRights and self.rights is not None:
            return self.rights if self.rights.id == pk else None
        if model is Wallpaper and self.wallpaper is not None:
            return self.wallpaper if (self.wallpaper.id == pk or self.wallpaper.public_id == pk) else None
        return None

    async def flush(self):
        return None

    async def commit(self):
        self.committed += 1

    async def delete(self, obj):
        if self.wallpaper is not None and obj in self.wallpaper.assets:
            self.wallpaper.assets.remove(obj)

    async def rollback(self):
        self.rolled_back += 1

    async def scalar(self, stmt):
        sql = str(stmt)
        if "FROM wallpaper_rights" in sql:
            return self.rights
        if "FROM wallpapers" in sql:
            return self.wallpaper
        return None

    async def scalars(self, stmt):
        sql = str(stmt)
        if "FROM admin_audit_logs" in sql:
            return SimpleNamespace(all=lambda: list(reversed(self.audit_logs)))
        if "FROM wallpaper_rights" in sql:
            return SimpleNamespace(all=lambda: [self.rights] if self.rights else [])
        if "FROM wallpapers" in sql:
            return SimpleNamespace(all=lambda: self.expired_list)
        return SimpleNamespace(all=lambda: [])


@pytest.mark.asyncio
async def test_rights_verification_rejects_source_url_only_and_missing_grant_or_credit():
    admin_user = _make_user("m8_admin", "admin")
    wp, rights = _make_wallpaper_with_rights(
        submission_status="pending",
        evidence_path=None,
        evidence_summary=None,
        granted_at=datetime.now(timezone.utc),
        required_credit="Creator Studio",
    )
    session = _GovernanceSession(wallpaper=wp, rights=rights)

    # 1. Source URL alone MUST fail verification (RIGHTS_EVIDENCE_REQUIRED)
    with pytest.raises(APIError) as exc_ev:
        await admin_router.review_rights_record(
            rights.id,
            RightsReviewRequest(
                status="verified",
                public_display_allowed=True,
                source_url="https://example.com/just-a-link",
            ),
            session=session,
            admin=admin_user,
        )
    assert exc_ev.value.status_code == 422
    assert exc_ev.value.code == "RIGHTS_EVIDENCE_REQUIRED"

    # 2. Missing granted_at MUST fail verification (RIGHTS_GRANT_DATE_REQUIRED)
    rights.granted_at = None
    with pytest.raises(APIError) as exc_grant:
        await admin_router.review_rights_record(
            rights.id,
            RightsReviewRequest(
                status="verified",
                public_display_allowed=True,
                evidence_summary="Signed creator release PDF ticket #881",
            ),
            session=session,
            admin=admin_user,
        )
    assert exc_grant.value.status_code == 422
    assert exc_grant.value.code == "RIGHTS_GRANT_DATE_REQUIRED"

    # 3. Attribution required with missing credit MUST fail (RIGHTS_ATTRIBUTION_REQUIRED)
    rights.required_credit = None
    with pytest.raises(APIError) as exc_attr:
        await admin_router.review_rights_record(
            rights.id,
            RightsReviewRequest(
                status="verified",
                public_display_allowed=True,
                evidence_summary="Signed creator release PDF ticket #881",
                granted_at=datetime.now(timezone.utc),
            ),
            session=session,
            admin=admin_user,
        )
    assert exc_attr.value.status_code == 422
    assert exc_attr.value.code == "RIGHTS_ATTRIBUTION_REQUIRED"

    # 4. Valid evidence + granted_at + attribution succeeds and logs rights.verified
    res = await admin_router.review_rights_record(
        rights.id,
        RightsReviewRequest(
            status="verified",
            public_display_allowed=True,
            downloads_allowed=True,
            evidence_summary="Signed creator release PDF ticket #881",
            granted_at=datetime.now(timezone.utc),
            required_credit="Illustrated by Creator Studio",
            review_notes="Verified creator license",
        ),
        session=session,
        admin=admin_user,
    )
    assert res.data["status"] == "verified"
    assert rights.status == "verified"
    assert rights.evidence_summary == "Signed creator release PDF ticket #881"
    assert session.audit_logs[-1].action == "rights.verified"


@pytest.mark.asyncio
async def test_rights_revocation_requires_reason_populates_fields_and_audits(monkeypatch):
    admin_user = _make_user("m8_admin_rev", "admin")
    wp, rights = _make_wallpaper_with_rights(
        submission_status="approved",
        is_active=True,
        rights_status="verified",
        evidence_summary="Original upload consent",
        granted_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    wp.assets = [
        WallpaperAsset(id=uuid4(), wallpaper_id=wp.id, variant="original", bucket=settings.supabase_originals_bucket, object_path="o.webp", width=1920, height=1080, content_type="image/webp", size_bytes=1000, checksum_sha256="a" * 64),
        WallpaperAsset(id=uuid4(), wallpaper_id=wp.id, variant="preview", bucket=settings.supabase_previews_bucket, object_path="r-1/p.webp", width=1280, height=720, content_type="image/webp", size_bytes=500, checksum_sha256="b" * 64),
    ]
    session = _GovernanceSession(wallpaper=wp, rights=rights)

    deleted_paths: list[tuple[str, str]] = []

    async def _fake_delete(*, bucket: str, object_path: str):
        deleted_paths.append((bucket, object_path))

    monkeypatch.setattr(admin_router, "delete_image", _fake_delete)

    with pytest.raises(ValidationError):
        RightsReviewRequest(status="revoked", public_display_allowed=False)

    out = await admin_router.review_rights_record(
        rights.id,
        RightsReviewRequest(
            status="revoked",
            public_display_allowed=False,
            revocation_reason="Artist withdrew permission",
            review_notes="Rights revoked on notice",
        ),
        session=session,
        admin=admin_user,
    )
    assert out.data["status"] == "revoked"
    assert wp.is_active is False
    assert rights.revoked_by == admin_user.id
    assert rights.revoked_at is not None
    assert rights.revocation_reason == "Artist withdrew permission"
    assert deleted_paths == [("wallpaper-previews", "r-1/p.webp")]
    assert session.audit_logs[-1].action == "rights.revoked"


@pytest.mark.asyncio
async def test_request_info_keeps_artwork_private_and_preserves_staged_asset(monkeypatch):
    admin_user = _make_user("m8_mod", "admin")
    wp, rights = _make_wallpaper_with_rights(
        submission_status="pending",
        is_active=False,
        rights_status="pending",
    )
    wp.assets = [
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="original",
            bucket=settings.supabase_submission_bucket,
            object_path="pending/source.webp",
            width=1920,
            height=1080,
            content_type="image/webp",
            size_bytes=5000,
            checksum_sha256="c" * 64,
        )
    ]
    session = _GovernanceSession(wallpaper=wp, rights=rights)
    deleted: list[tuple[str, str]] = []

    async def _fake_delete(*, bucket: str, object_path: str):
        deleted.append((bucket, object_path))

    monkeypatch.setattr(admin_router, "delete_image", _fake_delete)

    with pytest.raises(ValidationError):
        ModerationRequest(action="request_info", reviewer_note="   ")
    with pytest.raises(ValidationError):
        ModerationRequest(action="reject", reviewer_note="")

    res = await admin_router.moderate_submission(
        wp.public_id,
        ModerationRequest(action="request_info", reviewer_note="Please upload license confirmation"),
        session=session,
        admin=admin_user,
    )
    assert res.data["submission_status"] == "info_requested"
    assert wp.submission_status == "info_requested"
    assert wp.is_active is False
    assert deleted == []
    assert session.audit_logs[-1].action == "submission.info_requested"
    assert is_wallpaper_publicly_displayable(wp) is False


@pytest.mark.asyncio
async def test_expiry_summary_and_expired_cleanup_auditing():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    assert summarize_rights_expiry(None, now=now) == (False, "no_expiry")
    assert summarize_rights_expiry(now + timedelta(days=30), now=now) == (False, "active")
    assert summarize_rights_expiry(now + timedelta(days=3), now=now) == (False, "expiring_soon")
    assert summarize_rights_expiry(now - timedelta(minutes=1), now=now) == (True, "expired")

    real_now = datetime.now(timezone.utc)
    wp, rights = _make_wallpaper_with_rights(
        submission_status="approved",
        is_active=True,
        rights_status="verified",
        evidence_summary="Time-limited license",
        granted_at=real_now - timedelta(days=30),
        expires_at=real_now - timedelta(hours=1),
    )
    assert is_wallpaper_publicly_displayable(wp, now=real_now) is False

    admin_user = _make_user("m8_expiry_admin", "admin")
    session = _GovernanceSession(expired_list=[wp])
    res = await admin_router.cleanup_expired_rights_wallpapers(session=session, admin=admin_user)
    assert res.data["deactivated_count"] == 1
    assert wp.is_active is False
    assert session.audit_logs[-1].action == "rights.expired_cleanup"


def test_storage_visibility_and_download_guardrails():
    wp, rights = _make_wallpaper_with_rights(
        submission_status="approved",
        is_active=True,
        rights_status="verified",
        evidence_summary="Signed creator consent",
        granted_at=datetime.now(timezone.utc) - timedelta(days=1),
        downloads_allowed=False,
    )
    wp.assets = [
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="original",
            bucket=settings.supabase_originals_bucket,
            object_path="wall/orig.webp",
            width=3840,
            height=2160,
            content_type="image/webp",
            size_bytes=123456,
            checksum_sha256="d" * 64,
        ),
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="preview",
            bucket=settings.supabase_previews_bucket,
            object_path="r-12345678/preview.webp",
            width=1280,
            height=720,
            content_type="image/webp",
            size_bytes=45678,
            checksum_sha256="e" * 64,
        ),
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="thumbnail",
            bucket=settings.supabase_previews_bucket,
            object_path="r-12345678/thumb.webp",
            width=640,
            height=360,
            content_type="image/webp",
            size_bytes=12345,
            checksum_sha256="f" * 64,
        ),
    ]

    # Public serializer NEVER reveals private originals or submissions bucket URLs
    serialized = wallpaper_to_read(wp)
    assert serialized.image_url is not None and "r-12345678/preview.webp" in serialized.image_url
    orig_assets = [a for a in serialized.assets if a.variant == "original"]
    assert orig_assets and orig_assets[0].url is None

    # Staged pending wallpaper exposes zero public URLs even for original asset
    staged_wp, _ = _make_wallpaper_with_rights(submission_status="pending", is_active=False)
    staged_wp.assets = [
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=staged_wp.id,
            variant="original",
            bucket=settings.supabase_submission_bucket,
            object_path="pending/secret.webp",
            width=1920,
            height=1080,
            content_type="image/webp",
            size_bytes=1000,
            checksum_sha256="1" * 64,
        )
    ]
    staged_read = wallpaper_to_read(staged_wp)
    assert staged_read.image_url is None
    assert staged_read.thumbnail_url is None
    assert all(a.url is None for a in staged_read.assets)


@pytest.mark.asyncio
async def test_download_route_blocks_disabled_downloads_and_non_original_buckets():
    wp, _rights = _make_wallpaper_with_rights(
        submission_status="approved",
        is_active=True,
        rights_status="verified",
        evidence_summary="Signed creator consent",
        granted_at=datetime.now(timezone.utc) - timedelta(days=1),
        downloads_allowed=False,
    )
    wp.assets = [
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="original",
            bucket=settings.supabase_originals_bucket,
            object_path="wall/orig.webp",
            width=1920,
            height=1080,
            content_type="image/webp",
            size_bytes=123456,
            checksum_sha256="d" * 64,
        )
    ]

    class _DlSession:
        async def scalar(self, _stmt):
            return wp

        async def commit(self):
            return None

    fake_req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
    with pytest.raises(APIError) as exc:
        await wallpapers_router.request_download(
            fake_req,
            wp.public_id,
            variant="original",
            session=_DlSession(),
            current_user=None,
        )
    assert exc.value.status_code == 403
    assert exc.value.code == "DOWNLOAD_NOT_PERMITTED"


@pytest.mark.asyncio
async def test_http_rbac_isolation_and_submission_detail_preview(monkeypatch):
    owner = _make_user("m8_http_owner", "owner")
    support = _make_user("m8_http_support", "support")
    sub_admin = _make_user("m8_http_sub", "sub_admin")
    wp, rights = _make_wallpaper_with_rights(
        submission_status="pending",
        is_active=False,
        rights_status="pending",
        evidence_summary="Creator upload ticket #44",
        granted_at=datetime.now(timezone.utc),
    )
    wp.assets = [
        WallpaperAsset(
            id=uuid4(),
            wallpaper_id=wp.id,
            variant="original",
            bucket=settings.supabase_submission_bucket,
            object_path="pending/preview-test.webp",
            width=1920,
            height=1080,
            content_type="image/webp",
            size_bytes=2000,
            checksum_sha256="2" * 64,
        )
    ]

    users_map: dict[UUID, User] = {u.id: u for u in (owner, support, sub_admin)}
    audit_logs: list[AdminAuditLog] = []

    class _HttpGovernanceDB:
        async def get(self, model, pk):
            if model is User:
                return users_map.get(UUID(pk) if isinstance(pk, str) else pk)
            return None

        async def execute(self, stmt):
            params = stmt.compile().params
            matched_user = None
            for val in params.values():
                uid = val if isinstance(val, UUID) else None
                if uid and uid in users_map:
                    matched_user = users_map[uid]
                    break
            return SimpleNamespace(scalar_one_or_none=lambda: matched_user)

        def add(self, obj):
            if isinstance(obj, AdminAuditLog):
                audit_logs.append(obj)

        async def flush(self):
            return None

        async def commit(self):
            return None

        async def rollback(self):
            return None

        async def scalar(self, stmt):
            sql = str(stmt)
            params = stmt.compile().params
            if "count(" in sql.lower() and "FROM wallpapers" in sql:
                return 1
            if "FROM wallpapers" in sql:
                return wp
            if "FROM wallpaper_rights" in sql:
                return rights
            if "FROM users" in sql:
                for val in params.values():
                    if isinstance(val, UUID) and val in users_map:
                        return users_map[val]
            return None

        async def scalars(self, stmt):
            sql = str(stmt)
            params = stmt.compile().params
            if "FROM user_permission_overrides" in sql:
                uid = next((v for v in params.values() if isinstance(v, UUID)), None)
                if uid == sub_admin.id:
                    return SimpleNamespace(
                        all=lambda: [
                            UserPermissionOverride(
                                id=uuid4(),
                                user_id=sub_admin.id,
                                permission="submissions:read",
                                effect="allow",
                            )
                        ]
                    )
                return SimpleNamespace(all=lambda: [])
            if "FROM admin_audit_logs" in sql:
                return SimpleNamespace(all=lambda: list(reversed(audit_logs)))
            if "FROM wallpapers" in sql:
                return SimpleNamespace(all=lambda: [wp])
            return SimpleNamespace(all=lambda: [])

    async def _fake_signed_url(*, bucket: str, object_path: str, expires_in: int = 120):
        return f"https://signed.example.local/{bucket}/{object_path}?exp={expires_in}"

    monkeypatch.setattr(admin_router, "create_signed_image_url", _fake_signed_url)
    app.dependency_overrides[get_db] = lambda: _HttpGovernanceDB()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            # 1. Unauthenticated requests blocked (401)
            assert (await client.get(f"/api/admin/submissions/{wp.public_id}")).status_code == 401
            assert (await client.patch(f"/api/admin/rights/{rights.id}/review", json={"status": "verified"})).status_code == 401

            # 2. Support can view submission queue, signed detail preview, and read-only rights records, and CANNOT mutate
            sup_hdr = {"Authorization": f"Bearer {_staff_token(support)}"}
            detail_sup = await client.get(f"/api/admin/submissions/{wp.public_id}", headers=sup_hdr)
            assert detail_sup.status_code == 200
            sup_payload = detail_sup.json()["data"]
            assert sup_payload["admin_preview_url"].startswith("https://signed.example.local/")
            assert len(sup_payload["rights_records"]) == 1

            assert (
                await client.patch(
                    f"/api/admin/submissions/{wp.public_id}",
                    headers=sup_hdr,
                    json={"action": "request_info", "reviewer_note": "Support should fail"},
                )
            ).status_code == 403
            assert (
                await client.patch(
                    f"/api/admin/rights/{rights.id}/review",
                    headers=sup_hdr,
                    json={"status": "verified"},
                )
            ).status_code == 403
            assert (await client.post("/api/admin/rights/cleanup-expired", headers=sup_hdr)).status_code == 403

            # 3. Sub-admin with ONLY submissions:read sees detail preview WITHOUT rights_records and CANNOT mutate
            sub_hdr = {"Authorization": f"Bearer {_staff_token(sub_admin)}"}
            detail_sub = await client.get(f"/api/admin/submissions/{wp.public_id}", headers=sub_hdr)
            assert detail_sub.status_code == 200
            assert detail_sub.json()["data"]["rights_records"] == []
            assert (
                await client.patch(
                    f"/api/admin/submissions/{wp.public_id}",
                    headers=sub_hdr,
                    json={"action": "approve", "reviewer_note": "Sub-admin should fail"},
                )
            ).status_code == 403

            # 4. Owner with MFA & step-up sees full rights records + signed preview
            own_hdr = {"Authorization": f"Bearer {_staff_token(owner)}"}
            detail_own = await client.get(f"/api/admin/submissions/{wp.public_id}", headers=own_hdr)
            assert detail_own.status_code == 200
            own_payload = detail_own.json()["data"]
            assert len(own_payload["rights_records"]) == 1
            assert own_payload["rights_records"][0]["has_permission_evidence"] is True
            assert own_payload["rights_records"][0]["expiry_status"] == "no_expiry"
    finally:
        app.dependency_overrides.clear()


def test_m8_frontend_governance_ui_and_public_attribution_safeguards():
    root = Path(__file__).resolve().parents[2]
    index_html = (root / "index.html").read_text(encoding="utf-8")
    dashboard_js = (root / "js" / "dashboard.js").read_text(encoding="utf-8")
    api_js = (root / "js" / "api.js").read_text(encoding="utf-8")
    app_js = (root / "js" / "app.js").read_text(encoding="utf-8")
    styles_css = (root / "css" / "styles.css").read_text(encoding="utf-8")

    # Security hygiene preserved
    assert "innerHTML" not in dashboard_js
    for forbidden in ("localStorage", "sessionStorage", "animewall_token"):
        assert forbidden not in dashboard_js

    # API client wrappers present
    for fn in ("getSubmissionDetail", "addRightsRecord", "reviewRights", "create"):
        assert fn in api_js
    assert "isFormData" in api_js

    # Dashboard governance workflow controls & states present
    for token in (
        "info_requested",
        "Request More Info",
        "Reject Submission",
        "Verify Rights",
        "Revoke Rights",
        "Governance Audit History",
        "Submit Verified Artwork",
        "My Artwork Submissions",
        "_isSafeUrl",
        "admin_preview_url",
        "dashboard-submission-form",
    ):
        assert token in dashboard_js

    # Audit log filter options include M8 governance actions
    for act in ("submission.approved", "submission.info_requested", "rights.verified", "rights.revoked", "rights.expired_cleanup"):
        assert act in dashboard_js

    # Public modal attribution & licensing UI + demo masking
    for token in ('id="modal-license-box"', 'id="modal-license-value"', 'id="modal-attribution-text"', 'id="modal-license-link"'):
        assert token in index_html
    assert "modalLicenseValue" in app_js
    assert "Demo Preview Only" in app_js

    # Mobile responsive styles included
    assert ".dashboard-review-grid" in styles_css
    assert ".modal-license-box" in styles_css
    assert "@media (max-width: 768px)" in styles_css
