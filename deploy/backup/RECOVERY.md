# AnimeWall PostgreSQL Backup & Disaster Recovery Runbook

## 1. Architecture & Policy
- **Backup format:** PostgreSQL `pg_dump --format=custom --no-owner --no-privileges` (compressed `.dump`).
- **Atomic staging & overwrite protection:** Dumps stream to a temporary file, pass `pg_restore --list` TOC validation across all core AnimeWall tables, and only then promote to `animewall_backup_<YYYYMMDDTHHMMSSZ>.dump` with a companion `.dump.sha256` file. Existing valid backups are never overwritten.
- **Storage separation:** Backups are stored strictly **outside** the Git repository (`BACKUP_DIR`, e.g. `/var/backups/animewall` on Linux or `%LOCALAPPDATA%\AnimeWALL\backups` on Windows). Never store database dumps in the repository or in the artwork Supabase buckets (`wallpaper-submissions`, `wallpaper-originals`, `wallpaper-previews`).
- **Retention policy:** Defaults to `BACKUP_RETENTION_DAYS=14` and `BACKUP_RETENTION_MIN_COUNT=7` so at least 7 verified backups always remain even if scheduled jobs miss runs.

## 2. Security Controls
- Passwords never appear in `pg_dump`, `pg_restore`, `createdb`, or `dropdb` CLI arguments (`argv`); authentication passes via an ephemeral `0600` `PGPASSFILE` deleted immediately after execution.
- Backup directories use mode `0700` and archive/checksum files use mode `0600` on POSIX hosts.
- All logs and error messages scrub PostgreSQL credentials automatically (`***`).
- Protect backups at rest using host disk/volume encryption (e.g., LUKS/dm-crypt or encrypted managed block storage), restricted OS ownership, and optional off-host encrypted replication (e.g., GPG/age encryption before transferring to dedicated off-site backup storage).

## 3. Managed PostgreSQL Considerations
- When deploying on a managed PostgreSQL provider, enable the provider's native automated daily snapshots and Point-in-Time Recovery (PITR) if offered, **and** retain logical `pg_dump` exports + isolated restore verification (`verify_restore.py`) for portable, provider-independent disaster recovery drills.
- Ensure the restore-verification account has permissions on an isolated non-production test server/database (`DATABASE_RESTORE_TEST_URL`). Never point `DATABASE_RESTORE_TEST_URL` at production `DATABASE_URL`.

## 4. Exact CLI Commands

### Run Verified Backup + Retention Cleanup
```bash
cd backend
python -m app.scripts.backup_database
```

### Run Retention Cleanup Only (Dry Run & Live)
```bash
cd backend
python -m app.scripts.cleanup_backups --dry-run
python -m app.scripts.cleanup_backups --retention-days 14 --min-keep 7
```

### Run Isolated Restore Verification
Requires `DATABASE_RESTORE_TEST_URL` pointing to a dedicated isolated test server/database distinct from `DATABASE_URL`:
```bash
cd backend
python -m app.scripts.verify_restore --expected-revision 20261204_m4_granular_rbac
```
(Replace `--expected-revision` with `alembic heads` output whenever new migrations are applied.)

## 5. Scheduling Templates

### Linux (systemd timer — recommended)
1. Copy `deploy/backup/animewall-backup.service` and `deploy/backup/animewall-backup.timer` to `/etc/systemd/system/`.
2. Replace `YOUR_SERVICE_USER` / `YOUR_SERVICE_GROUP`, create `/var/backups/animewall` with `chmod 700`, and restrict `/etc/animewall/backend.env` to `chmod 600`.
3. Enable and verify:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now animewall-backup.timer
   sudo systemctl status animewall-backup.timer
   ```

### Linux (cron alternative)
Review `deploy/backup/animewall-backup.cron` and install it in the backup service user's crontab (`crontab -e`).

### Windows Development Usage
1. Ensure PostgreSQL CLI tools (`pg_dump.exe`, `pg_restore.exe`, `createdb.exe`, `dropdb.exe`) are installed (or set `BACKUP_PG_BIN_DIR` in `backend/.env`).
2. Run a manual backup safely into `%LOCALAPPDATA%\AnimeWALL\backups`:
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m app.scripts.backup_database
   ```
3. Optional Windows Task Scheduler: create a scheduled task invoking `backend\.venv\Scripts\python.exe` with arguments `-m app.scripts.backup_database` and Working Directory set to `<repo>\backend`.

## 6. Emergency Production Restore Procedure
1. **Verify integrity before touching any database:**
   ```bash
   sha256sum -c /var/backups/animewall/animewall_backup_<TIMESTAMP>.dump.sha256
   pg_restore --list /var/backups/animewall/animewall_backup_<TIMESTAMP>.dump | head -n 40
   ```
2. **Provision a fresh target database** (preserve the damaged database for forensics rather than overwriting blindly):
   ```bash
   createdb --host YOUR_DB_HOST --port 5432 --username YOUR_ADMIN_USER animewall_recovered
   pg_restore --no-owner --no-privileges --exit-on-error --host YOUR_DB_HOST --port 5432 --username YOUR_ADMIN_USER --dbname animewall_recovered /var/backups/animewall/animewall_backup_<TIMESTAMP>.dump
   ```
3. Verify Alembic revision matches `alembic heads`, check row counts and `/api/health/ready`, then switch application `DATABASE_URL` cleanly and restart `python -m app.server`.
