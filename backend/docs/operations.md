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

A user declaration is not itself proof of distribution rights. A wallpaper remains hidden until an administrator verifies the artwork permission record and the wallpaper is approved. Public publishing requires a verified, currently effective, unexpired, worldwide public-display permission and complete required attribution. Downloads additionally require `downloads_allowed`. If any additional rights records are attached (for example character IP or trademarks), every attached record is checked too.

Admin moderation flow:

1. `GET /api/admin/submissions?submission_status=pending`.
2. For each candidate, inspect `GET /api/admin/wallpapers/{public_id}/rights`.
3. Review permission evidence and rights-holder/license details outside the API; only verify permissions that you have actually confirmed.
4. `PATCH /api/admin/rights/{rights_id}/review` with `status=verified` plus accurate grant, expiry, territory and allowed-use fields.
5. `PATCH /api/admin/submissions/{public_id}` with `action=approve` only after the rights record is verified and the preview/download assets can be promoted.

## 6. Admin setup

Public registration always makes a regular user. After registering a trusted administrator, promote that exact account directly in PostgreSQL once:

```sql
UPDATE users SET role = 'admin' WHERE email = 'YOUR_VERIFIED_ADMIN_EMAIL';
```

The `/api/admin` routes enforce role checks on the server. Changing a user's role or active state through the admin endpoint increments `token_version`, invalidating previous tokens.

## 7. Operational limitations

- Newsletter requests are stored as `pending`; no mail is sent until an email-confirmation provider and unsubscribe flow are configured.
- Download analytics count signed URL issuance, not a confirmed completed transfer.
- View counters increment on `POST /api/wallpapers/{public_id}/views`; rate limiting should be added at the edge/API gateway before public launch.
- This package does not alter the frontend. The UI must use the API contract in `api-contract.md`.
- Production launch still requires HTTPS, automated database backups, Supabase bucket policies, rate limiting, monitoring, and a documented data retention policy.
