# AnimeWall Backend

**Find Your Anime Aesthetic.**

FastAPI + PostgreSQL backend for AnimeWall. The service provides authentication, categories, public wallpaper discovery, collections, favorites, private image submissions, rights moderation, signed downloads and admin content management.

## Current features

- JWT access authentication, Argon2id password hashing, profile and logout/session invalidation.
- Public categories and wallpaper browsing with search, category, anime, resolution, orientation, collection and featured filters.
- Sort modes: `latest`, `popular`, `trending`, `likes` and `downloads`.
- Pagination metadata (`page`, `page_size`, `pages`, `has_next`, `has_previous`) while retaining legacy `limit`/`offset` parameters.
- Public collections and collection detail endpoints.
- Authenticated server-side favorites; guest favorites can remain in frontend local storage.
- Multipart wallpaper submissions with actual image validation, re-encoding to WebP, EXIF metadata removal and private staging storage.
- Rights records and admin-only verification before public publishing or downloads.
- Variant-aware short-lived signed download URLs and download-issuance analytics.
- Admin dashboard, user management, submission moderation, wallpaper/category/collection management and safe soft-delete/storage cleanup.
- Newsletter request capture. Entries remain `pending` until an email-confirmation provider is configured; the API does not send marketing email yet.
- Health checks, request IDs, CORS configuration, API error envelopes and automated tests.

## Requirements

- Python 3.12+
- PostgreSQL 14+
- Supabase Storage (required for image submission, public previews and signed downloads)

## Setup (Windows)

```cmd
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if not exist .env copy .env.example .env
```

Configure `.env` locally. Never commit or upload it.

```env
DATABASE_URL=postgresql+asyncpg://USER:URL_ENCODED_PASSWORD@127.0.0.1:5432/animewall_db
JWT_SECRET_KEY=GENERATE_A_LONG_RANDOM_SECRET
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=15
SUPABASE_URL=https://YOUR_PROJECT.supabase.co
SUPABASE_SERVICE_ROLE_KEY=YOUR_SERVER_ONLY_SERVICE_ROLE_KEY
SUPABASE_SUBMISSION_BUCKET=wallpaper-submissions
SUPABASE_ORIGINALS_BUCKET=wallpaper-originals
SUPABASE_PREVIEWS_BUCKET=wallpaper-previews
SUPABASE_SIGNED_URL_EXPIRE_SECONDS=60
CORS_ORIGINS=["http://127.0.0.1:5500","http://localhost:5500"]
APP_ENV=development
DEBUG=false
```

If the database password contains reserved URL characters such as `@`, `:`, `/`, `#` or `%`, URL-encode the password portion of `DATABASE_URL`.

## Supabase buckets

Create three buckets with these exact names (or change the matching environment variables):

| Bucket | Access | Use |
|---|---|---|
| `wallpaper-submissions` | Private | Original files awaiting moderation |
| `wallpaper-originals` | Private | Full-resolution source files; served only by short-lived signed URLs |
| `wallpaper-previews` | Public read | Sanitized WebP preview and thumbnail assets |

Keep the Supabase service-role key in the backend `.env` only. Do not put it in frontend JavaScript or a public repository. The preview bucket must allow public reads; the other two must remain private.

## Database migrations

Apply all migrations:

```cmd
python -m alembic upgrade head
```

Check the current revision:

```cmd
python -m alembic current
```

The latest migration adds `submission_status`, moderation metadata, collections, collection memberships, favorites, download events and newsletter subscriber records. It is additive; it does not drop or recreate existing user/category/wallpaper tables.

## Run the API

```cmd
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Swagger: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc
- OpenAPI JSON: http://127.0.0.1:8000/openapi.json
- Liveness: http://127.0.0.1:8000/api/health/live
- Readiness: http://127.0.0.1:8000/api/health/ready

## Tests

```cmd
python -m pytest -q
```

## API overview

See [`docs/api-contract.md`](docs/api-contract.md) for endpoint details and response shape. See [`docs/operations.md`](docs/operations.md) for moderation, rights, storage and admin setup.

## Admin account

Public registration always creates a regular `user`. Never send an admin role from the public client. Promote the first trusted administrator directly in PostgreSQL after registering that account:

```sql
UPDATE users SET role = 'admin' WHERE email = 'YOUR_VERIFIED_ADMIN_EMAIL';
```

Use a verified account you control. Subsequent role changes should use the authenticated admin API. Admin endpoints are enforced server-side by the user's database role, not by frontend visibility.

## Important limitations

- The frontend must call these endpoints and map the response aliases (`anime`, `artist`, `category`, `image`, `thumb`, `likes`, `downloads`) as needed. This backend package does not modify frontend code.
- Signed download issuance is counted when the API issues a signed URL; it cannot prove that a browser completed the download.
- Newsletter records stay pending until a proper confirmation email provider and unsubscribe workflow are configured.
- A rights record must be reviewed by an administrator. A user-provided credit line, source URL or upload alone is not proof of distribution permission.
- Configure production HTTPS, database backups, Supabase bucket policies, request rate limits and monitoring before public launch.

---

**Made by Stoicdot**
