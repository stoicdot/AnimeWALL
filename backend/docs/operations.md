# AnimeWall Backend Operations

## 1. Local prerequisites

- Python 3.12+
- PostgreSQL 14+
- Dependencies from `requirements.txt`
- Supabase project/storage only when image upload, previews or signed downloads are used

Copy `.env.example` to `.env`, then set a real database URL, a long random `JWT_SECRET_KEY`, and (when using images) the Supabase URL and server-only service-role key. URL-encode reserved characters in the PostgreSQL password. Never commit `.env`.

## 2. Database migration and backup

Before applying the new migration to an existing database, make a PostgreSQL backup. For a local database in Windows CMD:

```cmd
pg_dump -h 127.0.0.1 -U animewall_app -d animewall_db -Fc -f animewall_before_features.dump
```

Then, from the backend directory with its virtual environment active:

```cmd
python -m alembic current
python -m alembic upgrade head
python -m alembic current
```

The new revision is additive: it creates collection, favorite, download-event and newsletter tables and adds moderation fields to wallpapers. Existing active + rights-verified wallpaper rows are marked `approved`; other rows are marked `pending`. It does not remove existing wallpapers, users, categories or assets.

Restore a custom-format backup to a separate database for recovery/testing with `pg_restore`; do not restore over your live DB without a deliberate recovery plan.

## 3. Supabase Storage buckets

Create these buckets with exact names (or keep `.env` names in sync):

| Bucket | Visibility | Contents |
|---|---|---|
| `wallpaper-submissions` | Private | Uploaded image while moderation is pending. |
| `wallpaper-originals` | Private | Original, 2K, 1080p and mobile download renditions. |
| `wallpaper-previews` | Public read | Re-encoded preview and thumbnail only. |

The service-role key must be server-side only. The API makes signed URLs for private download assets. Do not set the originals/submissions buckets to public.

## 4. Image pipeline

Submission pipeline: authenticate user → validate MIME and image signature → check 15 MiB / pixel / dimension limits → reject animated images → apply EXIF orientation → re-encode sanitized WebP variants → upload the highest-resolution file to the private submissions bucket → save pending wallpaper and rights records. On approval the API generates private download variants and public preview/thumbnail variants.

If the API returns `STORAGE_UNAVAILABLE`, check bucket existence, Supabase URL, service-role key and Storage permissions. If an approval transaction fails after assets were uploaded, the API attempts to remove newly-created destination objects; failed cleanup is logged for operator follow-up. A staging source is deleted only after the database commit succeeds.

## 5. Rights review and publishing

A user declaration or `source_url` link is not itself proof of distribution rights. A wallpaper remains hidden until an authorized staff member verifies the artwork permission record (`evidence_summary` or `permission_evidence_path`, valid `granted_at`, and complete `required_credit` when `attribution_required` is enabled) and a moderator approves publication. Public publishing requires `submission_status = 'approved'`, a verified, currently effective, unexpired, worldwide public-display permission, and complete required attribution. Downloads additionally require `downloads_allowed = true` and a private asset in `wallpaper-originals`.

Admin moderation flow (enforced via granular RBAC and staff MFA):

1. `GET /api/admin/submissions?submission_status=pending` (and `info_requested` for resubmitted holds).
2. Inspect full metadata, 120-second admin-signed private preview URL, rights records, and audit history via `GET /api/admin/submissions/{public_id}` (rights details returned only when caller holds `wallpapers:rights.read` or `rights:manage`).
3. Confirm permission evidence outside/inside ticket documentation (`evidence_summary` / `permission_evidence_path`); never verify on `source_url` alone (`422 RIGHTS_EVIDENCE_REQUIRED`).
4. `PATCH /api/admin/rights/{rights_id}/review` with `status=verified` (or `rejected` / `revoked` with explicit `revocation_reason`).
5. `PATCH /api/admin/submissions/{public_id}` with:
   - `action=approve` (requires verified rights; generates versioned `r-<hash>` preview/thumbnail paths with `cache_control="60"`),
   - `action=request_info` (mandatory `reviewer_note`; keeps artwork hidden and staged upload intact), or
   - `action=reject` (mandatory `reviewer_note`; removes staged upload object and marks `storage_cleanup_pending` on cleanup failure).
6. Run `POST /api/admin/rights/cleanup-expired` periodically or via the dashboard to deactivate expired rights records and remove their public previews.

## 6. Admin setup

Public registration creates regular `user` accounts. Staff privileges use five roles (`owner`, `admin`, `sub_admin`, `support`, `user`), mandatory TOTP MFA enrollment for staff, and single-Owner governance (`stoicdot`). Granular permissions for `sub_admin` and user role/MFA resets are managed by the `owner` (with step-up MFA) via the dashboard/admin API rather than manual SQL promotion after initial bootstrap.

## 7. Catalog reality, readiness & operational limitations

- **Current verified catalog state (`animewall_db`):** `1` verified non-test production artwork (`wall-8e2ed2a90eb14e20a4ffb7723f19f411`, "Riverside Spring", display-only `downloads_allowed=false`) plus `3` inactive/rejected test artifacts. Public Beta verified target (`8`) requires **7 additional genuinely verified artworks**.
- **Demo showcase (`js/data.js`):** 23 external Unsplash demo preview items remain intentionally disabled from verified status (`ANIMEWALL_SHOW_DEMO_SHOWCASE = true`) with public modal license/download claims masked until the verified catalog reaches at least 8 published non-test artworks.
- **Migration head:** `20261205_m8_rights_governance` (adds `info_requested` status and `evidence_summary`, `revoked_by`, `revoked_at`, `revocation_reason` on `wallpaper_rights`).
- Newsletter requests are stored as `pending`; no mail is sent until an email-confirmation provider and unsubscribe flow are configured.
- Download analytics count signed URL issuance, not a confirmed completed transfer.
- Production launch still requires verified artwork intake (7 remaining artworks), HTTPS/Nginx edge termination, live Redis instance, automated PostgreSQL backups, and configured monitoring/email providers.
