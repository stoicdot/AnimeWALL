# AnimeWall Production Deployment Checklist (Generic Host-Agnostic Template)

## 1. Backend Configuration
1. Copy `backend/.env.production.example` to `backend/.env` and fill in real values for `DATABASE_URL`, `JWT_SECRET_KEY` (>= 32 high-entropy characters), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `CORS_ORIGINS` (`https://...`), `RATE_LIMIT_REDIS_URL`, and `TRUSTED_PROXY_HOSTS`.
2. Verify Alembic migrations against production PostgreSQL:
   ```bash
   cd backend
   alembic upgrade head
   ```
3. Start the API server via the proxy-aligned entry point so Uvicorn `proxy_headers` / `forwarded_allow_ips` match `TRUSTED_PROXY_HOSTS`:
   ```bash
   HOST=127.0.0.1 PORT=8000 WEB_CONCURRENCY=4 python -m app.server
   ```

## 2. Frontend Runtime Configuration
1. Copy `js/config.example.js` to `js/config.js` (or update `<meta name="animewall-api-base-url" content="...">` in `index.html`).
2. Set `window.ANIMEWALL_ENV = 'production'` and `window.ANIMEWALL_API_BASE_URL` to either:
   - `"/api"` when frontend and `/api/*` are served under the same HTTPS origin via Nginx.
   - `"https://api.YOUR_DOMAIN/api"` when API is hosted on a separate origin (ensure `CORS_ORIGINS` includes the exact `https://` frontend origin).
3. Missing or invalid `ANIMEWALL_API_BASE_URL` in production fails explicitly (`API_CONFIG_ERROR`) and never falls back to `localhost`.

## 3. Nginx & HTTPS Termination
1. Copy `deploy/nginx/snippets/*.conf` to `/etc/nginx/snippets/` and `deploy/nginx/animewall.conf.template` to `/etc/nginx/sites-available/animewall.conf`, replace `YOUR_APP_DOMAIN` / `YOUR_API_DOMAIN` and TLS cert paths, test with `nginx -t`, and reload.
2. Confirm HTTP (`:80`) redirects `301` to HTTPS (`:443`), `Strict-Transport-Security` appears only on HTTPS responses (`HTTPS_ENABLED=true`), and `/docs` / `/redoc` / `/openapi.json` return `404`.
3. Verify shared Redis rate-limit counters across multiple backend workers (`WEB_CONCURRENCY > 1`) before opening production traffic.
