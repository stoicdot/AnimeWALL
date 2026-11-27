# AnimeWall Backend Enhancement Notes

## What changed

This package builds on the uploaded FastAPI/PostgreSQL backend. The original source archive was not overwritten; this is a separate enhanced copy.

- Added persistent collections and collection membership APIs.
- Added authenticated favorites and database-backed favorite counts.
- Expanded wallpaper discovery filters, sort modes, search aliases, pagination metadata and filter-option endpoint.
- Added related-wallpaper lookup and explicit view counter endpoint.
- Added variant-aware short-lived signed downloads and download-URL issuance analytics.
- Added multipart image submissions, image format/dimension/pixel validation, EXIF normalization, metadata-stripped WebP renditions and private staging storage.
- Added rights inspection/review endpoints and admin moderation, user management, dashboard, wallpaper/category/collection management and retryable storage cleanup.
- Added newsletter request capture with explicit consent. Entries remain pending; no email is sent until a confirmation provider is configured.
- Added `.env.example`, `.gitignore`, API contract docs and operations docs.

## Verification performed in the build workspace

- `python -m compileall -q app alembic tests` — passed.
- `python -m pytest -q` — **101 passed**.
- `python -m alembic upgrade head --sql` — completed and generated the full PostgreSQL upgrade SQL.
- `python -m alembic downgrade 20261118_animewall_features:c9bfe7692597 --sql` — completed and generated the downgrade SQL.
- FastAPI OpenAPI generation — successful; 37 API paths registered, including multipart submission request body.
- SQLAlchemy ORM mapper configuration — successful; 10 tables registered in metadata.
- `.env.example` settings parse — successful.

## What was not live-tested here

This build workspace did not have access to your local PostgreSQL instance or your Supabase project credentials. Therefore, the migration SQL was generated and checked offline, but it was not applied to your real database. Supabase uploads, signed URL access and bucket policies were not exercised against a live Supabase project. Apply the migration only after taking the database backup described in `docs/operations.md`, then verify readiness and storage using your own `.env`.

## Important behavior

- Existing published wallpapers that are active and rights-verified are backfilled as `approved` by the new migration; other existing wallpapers are marked `pending`.
- Public display requires administrator-reviewed, verified, effective and worldwide display permissions. Downloads additionally require explicit download permission.
- Private original/download assets do not get public URLs. Only preview and thumbnail renditions in the configured public preview bucket are exposed.
- A download statistic records signed URL issuance, not proof that the browser completed the download.
- The frontend files are not modified in this package. Antigravity can use `docs/api-contract.md` to connect the UI.
