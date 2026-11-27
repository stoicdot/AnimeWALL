# AnimeWall API Contract

Base URL for local development: `http://127.0.0.1:8000/api`. Interactive OpenAPI docs are available at `/docs`. JSON success responses use a `data` envelope unless the endpoint is a paginated list. Error responses use `error.code`, `error.message`, `error.details`, and `error.request_id`.

## Authentication

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | Public | Create a regular user account and return an access token. |
| POST | `/auth/login` | Public | Authenticate with email/password. |
| GET | `/auth/me` | Bearer | Return the current user. |
| POST | `/auth/logout` | Bearer | Increment token version and invalidate current user tokens. |

New registrations can never choose the `admin` role. The first administrator must be promoted by a trusted database operator; subsequent role changes can be made through the admin API.

## Public discovery

| Method | Path | Useful parameters |
|---|---|---|
| GET | `/categories` | Lists active categories and live published counts. |
| GET | `/categories/{slug}` | Category details and published count. |
| GET | `/wallpapers` | `page`, `page_size`, `limit`, `offset`, `q`/`search`, `category`, `category_id`, `anime`, `resolution`, `orientation`, `collection`, `featured`, `sort`. |
| GET | `/wallpapers/filters` | Active anime, resolution and orientation values. |
| GET | `/wallpapers/{public_id}` | Wallpaper details and public preview metadata. |
| GET | `/wallpapers/{public_id}/related` | `limit` (1–24). |
| POST | `/wallpapers/{public_id}/views` | Records one detail view. |
| GET | `/collections` | Active curated collections. |
| GET | `/collections/{slug}` | Collection details and published wallpapers. |

Sort options: `latest`, `popular`, `trending`, `likes`, `downloads`. Orientation values: `landscape`, `portrait`, `ultrawide`. `category` accepts a category slug or exact category name. `q` and `search` are aliases. `page_size` and `limit` are capped at 100. Responses include `total`, `page`, `page_size`, `pages`, `has_next`, and `has_previous`.

Wallpaper list/detail objects expose canonical metadata plus frontend-compatible aliases: `anime`, `artist`, `category`, `image`, `thumb`, `likes`, `downloads`, `views`. Public URLs are returned only for preview/thumbnail variants in the public preview bucket. Private download assets never receive public URLs.

## User actions

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/favorites` | Bearer | List current user's saved wallpapers. |
| POST | `/favorites/{public_id}` | Bearer | Add a favorite; repeated requests are idempotent. |
| DELETE | `/favorites/{public_id}` | Bearer | Remove a favorite. |
| POST | `/wallpapers/{public_id}/downloads?variant=original` | Optional Bearer | Issue a short-lived signed URL if download rights are verified. Variants: `original`, `2k`, `1080p`, `mobile`. |
| POST | `/submissions` | Bearer | Multipart image submission with metadata and rights declarations. |
| GET | `/submissions/me` | Bearer | List the current user's submissions and moderation status. |
| POST | `/newsletter` | Public + consent | Record a newsletter request. It remains pending until a confirmation provider is integrated. |

The download endpoint counts URL issuance, not confirmed browser completion. Signed URLs expire using `SUPABASE_SIGNED_URL_EXPIRE_SECONDS`.

### Multipart submission fields

Required: `file`, `title`, `anime_name`, `category_slug` (or `category_id`), `license_name`. Optional fields include `description`, `artist_name`, `license_url`, `source_url`, `rights_holder_name`, permission flags, `required_credit`, `territory_scope`, `territory_details`, timezone-aware `granted_at`, and comma-separated `tags`. Supported files are JPEG, PNG and WebP up to 15 MiB. Animated images are rejected. Images are re-encoded to metadata-stripped WebP before private staging upload.

## Admin API

All routes below require an authenticated user whose database `role` is `admin`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/admin/dashboard` | Live user, wallpaper, download-issuance, pending submission and pending newsletter counts. |
| GET | `/admin/users` | Search and paginate users. |
| PATCH | `/admin/users/{user_id}` | Update role/active status and invalidate that user's existing tokens. |
| GET | `/admin/submissions` | Filter/paginate pending, approved, rejected or all submissions. |
| PATCH | `/admin/submissions/{public_id}` | Approve/reject after permission review; approval creates storage variants. |
| POST | `/admin/wallpapers` | Create a curated metadata record and optionally register asset metadata. |
| PATCH | `/admin/wallpapers/{public_id}` | Update metadata and publish/unpublish after rights checks. |
| DELETE | `/admin/wallpapers/{public_id}` | Soft-delete and flag storage cleanup. |
| POST | `/admin/wallpapers/{public_id}/cleanup-storage` | Retry storage deletion for a soft-deleted wallpaper. |
| GET | `/admin/wallpapers/{public_id}/rights` | Inspect rights records before moderation. |
| POST | `/admin/wallpapers/{public_id}/rights` | Attach a rights record. |
| PATCH | `/admin/rights/{rights_id}/review` | Verify/reject/revoke a rights record and update permission facts. |
| POST/PATCH/DELETE | `/admin/categories[/{slug}]` | Create, update or deactivate a category. |
| POST/PATCH/DELETE | `/admin/collections[/{slug}]` | Create, update or deactivate a collection. |
| POST/DELETE | `/admin/collections/{slug}/wallpapers[/{public_id}]` | Add/remove a published wallpaper from a collection. |

## Common examples

```http
GET /api/wallpapers?page=1&page_size=24&sort=popular&category=dark-fantasy
GET /api/wallpapers?q=naruto&orientation=portrait&resolution=1080p
POST /api/favorites/wall-xxxxxxxx
DELETE /api/favorites/wall-xxxxxxxx
POST /api/wallpapers/wall-xxxxxxxx/downloads?variant=1080p
```

Bearer-protected requests use `Authorization: Bearer <access_token>`. Never put a Supabase service-role key in browser code.
