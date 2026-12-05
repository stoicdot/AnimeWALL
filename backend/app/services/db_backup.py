"""PostgreSQL backup, SHA-256 verification, retention cleanup, and isolated restore testing."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
from urllib.parse import parse_qs, unquote, urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings

logger = logging.getLogger(__name__)

BACKUP_FILENAME_PREFIX = "animewall_backup_"
BACKUP_FILENAME_RE = re.compile(r"^animewall_backup_(\d{8}T\d{6}Z)(?:_[a-zA-Z0-9_-]+)?\.dump$")

CORE_REQUIRED_TABLES: tuple[str, ...] = (
    "alembic_version",
    "users",
    "user_sessions",
    "user_mfa_recovery_codes",
    "user_permission_overrides",
    "admin_audit_logs",
    "categories",
    "collections",
    "collection_wallpapers",
    "wallpapers",
    "wallpaper_assets",
    "wallpaper_rights",
    "favorites",
    "wallpaper_downloads",
    "newsletter_subscribers",
)

REPRESENTATIVE_COUNT_TABLES: tuple[str, ...] = (
    "users",
    "user_sessions",
    "user_mfa_recovery_codes",
    "user_permission_overrides",
    "admin_audit_logs",
    "categories",
    "wallpapers",
    "wallpaper_assets",
    "wallpaper_rights",
    "collections",
)

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_SYSTEM_DATABASES = {"postgres", "template0", "template1"}
_POSTGRES_URL_CRED_RE = re.compile(r"(postgres(?:ql)?(?:\+asyncpg)?://[^:/@\s]+:)([^@\s]+)(@)")


class BackupError(RuntimeError):
    """Base error for database backup, verification, retention, and restore workflows."""


class BackupConfigurationError(BackupError):
    """Raised when backup directory or PostgreSQL configuration is invalid or unsafe."""


class BackupExecutionError(BackupError):
    """Raised when pg_dump, pg_restore, or psql execution fails."""


class BackupIntegrityError(BackupError):
    """Raised when backup checksum or TOC verification fails."""


class RestoreSafetyError(BackupError):
    """Raised when a restore target is missing or unsafe (e.g. matches primary DB)."""


@dataclass(frozen=True, slots=True)
class PgConnectionParams:
    """Parsed PostgreSQL connection parameters kept free of serialized URL strings."""

    host: str
    port: int
    database: str
    username: str
    password: str
    sslmode: str | None = None

    @property
    def canonical_host(self) -> str:
        host_lower = self.host.strip().lower()
        return "__loopback__" if host_lower in _LOOPBACK_HOSTS else host_lower

    def safe_label(self) -> str:
        """Return a credential-free display identifier for logs."""
        return f"postgresql://{self.username}:***@{self.host}:{self.port}/{self.database}"

    def to_asyncpg_url(self, *, database_override: str | None = None) -> str:
        """Build an asyncpg URL for isolated SQLAlchemy inspection queries."""
        from urllib.parse import quote

        db_name = database_override or self.database
        user_enc = quote(self.username, safe="")
        pass_enc = quote(self.password, safe="")
        host_part = f"[{self.host}]" if ":" in self.host else self.host
        auth = f"{user_enc}:{pass_enc}@" if self.password else f"{user_enc}@"
        return f"postgresql+asyncpg://{auth}{host_part}:{self.port}/{quote(db_name, safe='')}"


@dataclass(frozen=True, slots=True)
class BackupIntegrityResult:
    """Verification outcome for a PostgreSQL custom-format backup archive."""

    dump_path: Path
    sha256_path: Path
    checksum_sha256: str
    size_bytes: int
    toc_entries: int
    tables_found: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BackupResult:
    """Metadata returned after creating and verifying a new PostgreSQL backup."""

    dump_path: Path
    sha256_path: Path
    checksum_sha256: str
    size_bytes: int
    created_at: datetime
    toc_entries: int
    tables_found: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetentionResult:
    """Summary of expired backup files removed or marked in dry-run mode."""

    scanned: int
    kept: int
    deleted: tuple[Path, ...]
    dry_run: bool


@dataclass(frozen=True, slots=True)
class RestoreVerificationResult:
    """Explicit PASS/FAIL outcome from an isolated PostgreSQL restore test."""

    passed: bool
    dump_path: Path
    temp_database: str
    alembic_revision: str | None
    tables_verified: tuple[str, ...]
    missing_tables: tuple[str, ...]
    row_counts: dict[str, int]
    orphan_counts: dict[str, int]
    cleaned_up: bool
    error: str | None = None


def redact_secrets(text_value: str, *secrets_to_mask: str | None) -> str:
    """Scrub database URLs and explicit secret values from error or log strings."""
    cleaned = _POSTGRES_URL_CRED_RE.sub(r"\1***\3", str(text_value or ""))
    for secret in secrets_to_mask:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def sanitize_pg_url(url: str) -> str:
    """Render a PostgreSQL URL safely with its password masked."""
    return redact_secrets(url)


def parse_pg_connection_params(url: str, *, label: str = "DATABASE_URL") -> PgConnectionParams:
    """Parse a SQLAlchemy or standard PostgreSQL URL into safe connection parameters."""
    raw = str(url or "").strip()
    if not raw:
        raise BackupConfigurationError(f"{label} is not configured.")

    normalized = raw
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgres://"):
        if normalized.startswith(prefix):
            normalized = "postgresql://" + normalized.removeprefix(prefix)
            break

    if not normalized.startswith("postgresql://"):
        raise BackupConfigurationError(f"{label} must be a PostgreSQL connection URL.")

    parsed = urlsplit(normalized)
    host = (parsed.hostname or "").strip()
    port = parsed.port or 5432
    database = unquote(parsed.path.lstrip("/")).strip()
    username = unquote(parsed.username or "").strip()
    password = unquote(parsed.password or "")

    if not host or not database or not username:
        raise BackupConfigurationError(f"{label} must specify host, database name, and username.")

    query = parse_qs(parsed.query)
    sslmode = None
    if "sslmode" in query and query["sslmode"]:
        sslmode = query["sslmode"][0].strip()
    elif "ssl" in query and query["ssl"]:
        ssl_val = query["ssl"][0].strip().lower()
        if ssl_val in {"require", "true", "verify-full", "verify-ca"}:
            sslmode = "require" if ssl_val == "true" else ssl_val

    return PgConnectionParams(
        host=host,
        port=port,
        database=database,
        username=username,
        password=password,
        sslmode=sslmode,
    )


def detect_repo_root(start_path: Path | None = None) -> Path | None:
    """Locate the repository root containing .git, if present."""
    current = (start_path or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def default_backup_dir() -> Path:
    """Return a default backup directory strictly outside the Git repository."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "AnimeWALL" / "backups"
    return Path.home() / ".local" / "share" / "animewall" / "backups"


def validate_backup_dir(
    backup_dir: Path | str | None,
    *,
    repo_root: Path | None = None,
    allow_inside_repo: bool = False,
) -> Path:
    """Resolve and secure the backup directory, forbidding storage inside the repo."""
    target = Path(backup_dir).expanduser() if backup_dir else default_backup_dir()
    resolved = target.resolve()

    if not allow_inside_repo:
        root = repo_root.resolve() if repo_root else detect_repo_root()
        if root is not None and (resolved == root or root in resolved.parents):
            raise BackupConfigurationError(
                "BACKUP_DIR cannot be inside the Git repository; store database backups in an external protected directory."
            )

    resolved.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(resolved, 0o700)
    return resolved


def resolve_pg_tool(tool_name: str, *, bin_dir: str | None = None) -> str:
    """Locate a PostgreSQL CLI binary safely without executing shell strings."""
    exe_suffix = ".exe" if os.name == "nt" else ""
    target_filename = f"{tool_name}{exe_suffix}" if not tool_name.endswith(exe_suffix) else tool_name

    if bin_dir:
        candidate = Path(bin_dir).expanduser() / target_filename
        if candidate.is_file():
            return str(candidate)
        raise BackupConfigurationError(f"PostgreSQL utility '{tool_name}' not found in BACKUP_PG_BIN_DIR.")

    found = shutil.which(tool_name)
    if found:
        return found

    if os.name == "nt":
        pg_root = Path(r"C:\Program Files\PostgreSQL")
        if pg_root.is_dir():
            for version_dir in sorted(pg_root.iterdir(), reverse=True):
                candidate = version_dir / "bin" / target_filename
                if candidate.is_file():
                    return str(candidate)

    raise BackupConfigurationError(
        f"PostgreSQL utility '{tool_name}' was not found on PATH. Install PostgreSQL client tools or set BACKUP_PG_BIN_DIR."
    )


def _escape_pgpass_field(value: str) -> str:
    return value.replace("\\", "\\\\").replace(":", "\\:")


@contextmanager
def pgpass_file_context(
    conn: PgConnectionParams,
    *,
    wildcard_database: bool = False,
) -> Iterator[Path]:
    """Create a temporary 0600 PGPASSFILE so passwords never appear in CLI args or env."""
    db_entry = "*" if wildcard_database else _escape_pgpass_field(conn.database)
    line = ":".join(
        [
            _escape_pgpass_field(conn.host),
            str(conn.port),
            db_entry,
            _escape_pgpass_field(conn.username),
            _escape_pgpass_field(conn.password),
        ]
    )

    fd, raw_path = tempfile.mkstemp(prefix="aw_pgpass_", suffix=".conf")
    pgpass_path = Path(raw_path)
    try:
        if os.name != "nt":
            os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(f"{line}\n")
        if os.name != "nt":
            os.chmod(pgpass_path, 0o600)
        yield pgpass_path
    finally:
        try:
            if pgpass_path.exists():
                pgpass_path.write_text("", encoding="utf-8")
                pgpass_path.unlink()
        except OSError:
            logger.warning("Could not remove temporary PGPASSFILE cleanly.")


def build_pg_env(*, pgpass_path: Path | None = None, sslmode: str | None = None) -> dict[str, str]:
    """Build sanitized subprocess environment for PostgreSQL CLI commands."""
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PGPASSWORD", "DATABASE_URL", "DATABASE_RESTORE_TEST_URL"}
    }
    if pgpass_path is not None:
        env["PGPASSFILE"] = str(pgpass_path)
    if sslmode:
        env["PGSSLMODE"] = sslmode
    return env


def build_pg_dump_command(
    conn: PgConnectionParams,
    output_file: Path,
    *,
    pg_dump_bin: str,
) -> list[str]:
    """Construct pg_dump arguments in custom format without embedding any password."""
    return [
        pg_dump_bin,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--host",
        conn.host,
        "--port",
        str(conn.port),
        "--username",
        conn.username,
        "--dbname",
        conn.database,
        "--file",
        str(output_file),
    ]


def build_pg_restore_list_command(dump_path: Path, *, pg_restore_bin: str) -> list[str]:
    """Construct pg_restore --list command for archive TOC integrity checks."""
    return [pg_restore_bin, "--list", str(dump_path)]


def build_pg_restore_command(
    conn: PgConnectionParams,
    dump_path: Path,
    *,
    target_database: str,
    pg_restore_bin: str,
) -> list[str]:
    """Construct pg_restore arguments targeting an isolated test database without secrets."""
    return [
        pg_restore_bin,
        "--no-owner",
        "--no-privileges",
        "--exit-on-error",
        "--host",
        conn.host,
        "--port",
        str(conn.port),
        "--username",
        conn.username,
        "--dbname",
        target_database,
        str(dump_path),
    ]


def _run_pg_command(
    cmd: Sequence[str],
    *,
    env: dict[str, str],
    secrets_to_mask: Sequence[str | None] = (),
    timeout_seconds: int = 300,
) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(
            list(cmd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except OSError as exc:
        raise BackupExecutionError(redact_secrets(f"Failed to start {cmd[0]}: {exc}", *secrets_to_mask)) from None
    except subprocess.TimeoutExpired:
        raise BackupExecutionError(f"PostgreSQL utility '{Path(cmd[0]).name}' timed out.") from None

    if proc.returncode != 0:
        safe_stderr = redact_secrets(proc.stderr.strip(), *secrets_to_mask)
        raise BackupExecutionError(
            f"PostgreSQL utility '{Path(cmd[0]).name}' failed (exit={proc.returncode}): {safe_stderr or 'no stderr output'}"
        )
    return proc


def compute_file_sha256(file_path: Path) -> str:
    """Stream-compute SHA-256 hex digest for a backup file."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def write_sha256_file(dump_path: Path, digest: str) -> Path:
    """Write standard sha256sum-compatible companion file with restricted permissions."""
    sha_path = dump_path.with_name(f"{dump_path.name}.sha256")
    if sha_path.exists():
        raise BackupIntegrityError(f"Refusing to overwrite existing checksum file: {sha_path.name}")
    sha_path.write_text(f"{digest}  {dump_path.name}\n", encoding="utf-8", newline="\n")
    if os.name != "nt":
        os.chmod(sha_path, 0o600)
    return sha_path


_SCHEMA_TABLE_RE = re.compile(r"\bTABLE\s+(?:public\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\b")
_DATA_TABLE_RE = re.compile(r"\bTABLE\s+DATA\s+(?:public\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\b")


def parse_pg_restore_toc(toc_output: str) -> tuple[int, tuple[str, ...]]:
    """Inspect pg_restore --list output for entry count and restored public table names."""
    entries = [line.strip() for line in toc_output.splitlines() if line.strip() and not line.lstrip().startswith(";")]
    found_tables: list[str] = []
    seen: set[str] = set()
    for line in entries:
        match = _DATA_TABLE_RE.search(line)
        if match:
            table_name = match.group(1)
            if table_name not in seen:
                seen.add(table_name)
                found_tables.append(table_name)
    return len(entries), tuple(found_tables)


def _validate_dump_file_header(dump_path: Path, *, check_signature: bool = True) -> int:
    """Verify archive exists, is non-empty, and starts with PostgreSQL custom-dump header."""
    if not dump_path.is_file():
        raise BackupIntegrityError(f"Backup archive not found: {dump_path}")

    size_bytes = dump_path.stat().st_size
    if size_bytes <= 0:
        raise BackupIntegrityError(f"Backup archive is empty: {dump_path.name}")

    if check_signature:
        with dump_path.open("rb") as handle:
            magic = handle.read(5)
        if magic != b"PGDMP":
            raise BackupIntegrityError(
                f"Backup archive header is invalid or incomplete (missing PGDMP signature): {dump_path.name}"
            )
    return size_bytes


def _validate_toc_completeness(
    toc_output: str,
    *,
    expected_tables: Sequence[str],
    archive_name: str,
) -> tuple[int, tuple[str, ...]]:
    """Validate pg_restore --list output for non-empty TOC, schema DDL, and table data."""
    toc_entries, tables_found = parse_pg_restore_toc(toc_output)
    if toc_entries <= 0:
        raise BackupIntegrityError(f"Backup archive TOC is empty: {archive_name}")

    entries = [line.strip() for line in toc_output.splitlines() if line.strip() and not line.lstrip().startswith(";")]
    schema_tables = {
        match.group(1)
        for line in entries
        if "TABLE DATA" not in line and (match := _SCHEMA_TABLE_RE.search(line)) is not None
    }
    if schema_tables:
        missing_schema = [table for table in expected_tables if table not in schema_tables]
        if missing_schema:
            raise BackupIntegrityError(
                f"Backup archive is missing required schema definitions ({', '.join(missing_schema)}): {archive_name}"
            )

    missing = [table for table in expected_tables if table not in tables_found]
    if missing:
        raise BackupIntegrityError(
            f"Backup archive is missing required tables ({', '.join(missing)}): {archive_name}"
        )
    return toc_entries, tables_found


def verify_backup_archive(
    dump_path: Path,
    *,
    expected_tables: Sequence[str] = CORE_REQUIRED_TABLES,
    pg_bin_dir: str | None = None,
    require_sha256_file: bool = True,
) -> BackupIntegrityResult:
    """Verify backup file existence, SHA-256 checksum, header, and pg_restore --list TOC integrity."""
    size_bytes = _validate_dump_file_header(dump_path, check_signature=False)

    actual_sha = compute_file_sha256(dump_path)
    sha_path = dump_path.with_name(f"{dump_path.name}.sha256")
    if require_sha256_file:
        if not sha_path.is_file():
            raise BackupIntegrityError(f"Missing companion checksum file: {sha_path.name}")
        raw_sha_line = sha_path.read_text(encoding="utf-8").strip()
        recorded_sha = raw_sha_line.split()[0].lower() if raw_sha_line else ""
        if not re.fullmatch(r"[a-f0-9]{64}", recorded_sha) or recorded_sha != actual_sha:
            raise BackupIntegrityError(f"SHA-256 checksum mismatch for backup archive: {dump_path.name}")

    _validate_dump_file_header(dump_path, check_signature=True)

    pg_restore_bin = resolve_pg_tool("pg_restore", bin_dir=pg_bin_dir)
    try:
        proc = _run_pg_command(
            build_pg_restore_list_command(dump_path, pg_restore_bin=pg_restore_bin),
            env=build_pg_env(),
        )
    except BackupExecutionError as exc:
        raise BackupIntegrityError(f"Incomplete or corrupt backup archive ({dump_path.name}): {exc}") from None

    toc_entries, tables_found = _validate_toc_completeness(
        proc.stdout,
        expected_tables=expected_tables,
        archive_name=dump_path.name,
    )

    return BackupIntegrityResult(
        dump_path=dump_path,
        sha256_path=sha_path,
        checksum_sha256=actual_sha,
        size_bytes=size_bytes,
        toc_entries=toc_entries,
        tables_found=tables_found,
    )


def create_verified_backup(
    *,
    database_url: str,
    backup_dir: Path | str | None = None,
    pg_bin_dir: str | None = None,
    expected_tables: Sequence[str] = CORE_REQUIRED_TABLES,
    allow_inside_repo: bool = False,
    now: datetime | None = None,
) -> BackupResult:
    """Run pg_dump in custom format, verify TOC integrity, and write SHA-256 checksum."""
    conn = parse_pg_connection_params(database_url, label="DATABASE_URL")
    resolved_dir = validate_backup_dir(backup_dir, allow_inside_repo=allow_inside_repo)
    pg_dump_bin = resolve_pg_tool("pg_dump", bin_dir=pg_bin_dir)
    pg_restore_bin = resolve_pg_tool("pg_restore", bin_dir=pg_bin_dir)

    created_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = created_at.strftime("%Y%m%dT%H%M%SZ")
    final_dump = resolved_dir / f"{BACKUP_FILENAME_PREFIX}{stamp}.dump"
    final_sha = resolved_dir / f"{final_dump.name}.sha256"
    if final_dump.exists() or final_sha.exists():
        raise BackupIntegrityError(f"Refusing to overwrite existing backup artifact: {final_dump.name}")

    tmp_dump = resolved_dir / f"{final_dump.name}.tmp_{os.getpid()}"
    if tmp_dump.exists():
        tmp_dump.unlink()

    try:
        with pgpass_file_context(conn) as pgpass_path:
            env = build_pg_env(pgpass_path=pgpass_path, sslmode=conn.sslmode)
            cmd = build_pg_dump_command(conn, tmp_dump, pg_dump_bin=pg_dump_bin)
            _run_pg_command(cmd, env=env, secrets_to_mask=(conn.password,))

        _validate_dump_file_header(tmp_dump)

        try:
            toc_proc = _run_pg_command(
                build_pg_restore_list_command(tmp_dump, pg_restore_bin=pg_restore_bin),
                env=build_pg_env(),
            )
        except BackupExecutionError as exc:
            raise BackupIntegrityError(f"Generated backup archive is incomplete or corrupt: {exc}") from None

        toc_entries, tables_found = _validate_toc_completeness(
            toc_proc.stdout,
            expected_tables=expected_tables,
            archive_name=final_dump.name,
        )

        digest = compute_file_sha256(tmp_dump)
        if final_dump.exists() or final_sha.exists():
            raise BackupIntegrityError(f"Refusing to overwrite existing backup artifact: {final_dump.name}")
        tmp_dump.replace(final_dump)
        if os.name != "nt":
            os.chmod(final_dump, 0o600)
        sha_path = write_sha256_file(final_dump, digest)
        size_bytes = final_dump.stat().st_size

        logger.info(
            "Verified PostgreSQL backup created: file=%s size_bytes=%d toc_entries=%d",
            final_dump.name,
            size_bytes,
            toc_entries,
        )
        return BackupResult(
            dump_path=final_dump,
            sha256_path=sha_path,
            checksum_sha256=digest,
            size_bytes=size_bytes,
            created_at=created_at,
            toc_entries=toc_entries,
            tables_found=tables_found,
        )
    except Exception:
        if tmp_dump.exists():
            try:
                tmp_dump.unlink()
            except OSError:
                pass
        raise


def _parse_backup_timestamp(filename: str) -> datetime | None:
    match = BACKUP_FILENAME_RE.match(filename)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def cleanup_expired_backups(
    *,
    backup_dir: Path | str | None,
    retention_days: int,
    min_keep_count: int = 7,
    dry_run: bool = False,
    now: datetime | None = None,
    allow_inside_repo: bool = False,
) -> RetentionResult:
    """Remove expired backup archives beyond retention_days while preserving min_keep_count."""
    if retention_days < 1:
        raise BackupConfigurationError("retention_days must be at least 1.")
    if min_keep_count < 1:
        raise BackupConfigurationError("min_keep_count must be at least 1.")

    resolved_dir = validate_backup_dir(backup_dir, allow_inside_repo=allow_inside_repo)
    reference_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = reference_now - timedelta(days=retention_days)

    candidates: list[tuple[datetime, Path]] = []
    for entry in resolved_dir.iterdir():
        if not entry.is_file():
            continue
        parsed_ts = _parse_backup_timestamp(entry.name)
        if parsed_ts is None:
            continue
        candidates.append((parsed_ts, entry))

    candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    deleted_paths: list[Path] = []
    kept_count = 0

    for idx, (created_ts, dump_path) in enumerate(candidates):
        if idx < min_keep_count or created_ts >= cutoff:
            kept_count += 1
            continue

        sha_path = dump_path.with_name(f"{dump_path.name}.sha256")
        deleted_paths.append(dump_path)
        if not dry_run:
            dump_path.unlink(missing_ok=True)
            if sha_path.exists():
                sha_path.unlink(missing_ok=True)

    return RetentionResult(
        scanned=len(candidates),
        kept=kept_count,
        deleted=tuple(deleted_paths),
        dry_run=dry_run,
    )


def assert_safe_restore_target(
    primary_database_url: str,
    restore_test_url: str | None,
) -> tuple[PgConnectionParams, PgConnectionParams]:
    """Ensure DATABASE_RESTORE_TEST_URL is separate from production/primary DATABASE_URL."""
    primary = parse_pg_connection_params(primary_database_url, label="DATABASE_URL")
    if not restore_test_url or not str(restore_test_url).strip():
        raise RestoreSafetyError(
            "DATABASE_RESTORE_TEST_URL must be configured before running restore verification."
        )
    restore = parse_pg_connection_params(restore_test_url, label="DATABASE_RESTORE_TEST_URL")

    if (
        restore.canonical_host == primary.canonical_host
        and restore.port == primary.port
        and restore.database.lower() == primary.database.lower()
    ):
        raise RestoreSafetyError(
            "Refusing restore verification: DATABASE_RESTORE_TEST_URL targets the primary DATABASE_URL database."
        )

    if restore.database.lower() in _SYSTEM_DATABASES:
        raise RestoreSafetyError(
            f"Refusing restore verification: target database '{restore.database}' is a reserved PostgreSQL system database."
        )

    return primary, restore


async def inspect_restored_database(
    restore_conn: PgConnectionParams,
    *,
    target_database: str,
    expected_alembic_revision: str | None = None,
    expected_tables: Sequence[str] = CORE_REQUIRED_TABLES,
) -> tuple[str | None, tuple[str, ...], tuple[str, ...], dict[str, int], dict[str, int]]:
    """Run read-only schema, Alembic revision, count, and integrity queries against temp restored DB."""
    engine = create_async_engine(
        restore_conn.to_asyncpg_url(database_override=target_database),
        pool_pre_ping=True,
        connect_args={"timeout": 10},
    )
    try:
        async with engine.connect() as conn:
            table_rows = await conn.execute(
                text(
                    "SELECT tablename FROM pg_catalog.pg_tables "
                    "WHERE schemaname = 'public' ORDER BY tablename"
                )
            )
            found_tables = tuple(row[0] for row in table_rows.all())
            missing_tables = tuple(t for t in expected_tables if t not in found_tables)

            alembic_revision: str | None = None
            if "alembic_version" in found_tables:
                rev_res = await conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
                rev_row = rev_res.first()
                alembic_revision = str(rev_row[0]) if rev_row else None

            if expected_alembic_revision and alembic_revision != expected_alembic_revision:
                raise BackupIntegrityError(
                    f"Restored Alembic revision {alembic_revision!r} does not match expected {expected_alembic_revision!r}."
                )

            row_counts: dict[str, int] = {}
            for table_name in REPRESENTATIVE_COUNT_TABLES:
                if table_name in found_tables:
                    cnt = await conn.scalar(text(f'SELECT COUNT(*) FROM "{table_name}"'))
                    row_counts[table_name] = int(cnt or 0)

            orphan_counts: dict[str, int] = {}
            if "wallpapers" in found_tables and "categories" in found_tables:
                orphan_counts["wallpapers_without_category"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM wallpapers w "
                            "LEFT JOIN categories c ON c.id = w.category_id "
                            "WHERE c.id IS NULL"
                        )
                    )
                    or 0
                )
            if "wallpaper_assets" in found_tables and "wallpapers" in found_tables:
                orphan_counts["assets_without_wallpaper"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM wallpaper_assets a "
                            "LEFT JOIN wallpapers w ON w.id = a.wallpaper_id "
                            "WHERE w.id IS NULL"
                        )
                    )
                    or 0
                )
            if "wallpaper_rights" in found_tables and "wallpapers" in found_tables:
                orphan_counts["rights_without_wallpaper"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM wallpaper_rights r "
                            "LEFT JOIN wallpapers w ON w.id = r.wallpaper_id "
                            "WHERE w.id IS NULL"
                        )
                    )
                    or 0
                )
            if "user_sessions" in found_tables and "users" in found_tables:
                orphan_counts["sessions_without_user"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM user_sessions s "
                            "LEFT JOIN users u ON u.id = s.user_id "
                            "WHERE u.id IS NULL"
                        )
                    )
                    or 0
                )
            if "user_mfa_recovery_codes" in found_tables and "users" in found_tables:
                orphan_counts["recovery_codes_without_user"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM user_mfa_recovery_codes r "
                            "LEFT JOIN users u ON u.id = r.user_id "
                            "WHERE u.id IS NULL"
                        )
                    )
                    or 0
                )
            if "user_permission_overrides" in found_tables and "users" in found_tables:
                orphan_counts["permission_overrides_without_user"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM user_permission_overrides p "
                            "LEFT JOIN users u ON u.id = p.user_id "
                            "WHERE u.id IS NULL"
                        )
                    )
                    or 0
                )
            if "users" in found_tables:
                orphan_counts["users_invalid_role"] = int(
                    await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM users "
                            "WHERE role NOT IN ('owner', 'admin', 'sub_admin', 'support', 'user')"
                        )
                    )
                    or 0
                )

            return alembic_revision, found_tables, missing_tables, row_counts, orphan_counts
    finally:
        await engine.dispose()


def verify_backup_restore(
    *,
    dump_path: Path,
    primary_database_url: str,
    restore_test_url: str | None,
    expected_alembic_revision: str | None = None,
    expected_tables: Sequence[str] = CORE_REQUIRED_TABLES,
    pg_bin_dir: str | None = None,
) -> RestoreVerificationResult:
    """Restore a verified backup into an isolated ephemeral database, validate data, and clean up."""
    _, restore_conn = assert_safe_restore_target(primary_database_url, restore_test_url)
    verify_backup_archive(dump_path, expected_tables=expected_tables, pg_bin_dir=pg_bin_dir)

    createdb_bin = resolve_pg_tool("createdb", bin_dir=pg_bin_dir)
    dropdb_bin = resolve_pg_tool("dropdb", bin_dir=pg_bin_dir)
    pg_restore_bin = resolve_pg_tool("pg_restore", bin_dir=pg_bin_dir)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    temp_db = f"animewall_restore_check_{stamp}_{secrets.token_hex(3)}"
    temp_db_created = False
    cleaned_up = False
    pending_result: RestoreVerificationResult | None = None

    try:
        with pgpass_file_context(restore_conn, wildcard_database=True) as pgpass_path:
            env = build_pg_env(pgpass_path=pgpass_path, sslmode=restore_conn.sslmode)

            # 1. Create a brand-new isolated ephemeral database (never drops or truncates existing DBs).
            _run_pg_command(
                [
                    createdb_bin,
                    "--host",
                    restore_conn.host,
                    "--port",
                    str(restore_conn.port),
                    "--username",
                    restore_conn.username,
                    "--maintenance-db",
                    restore_conn.database,
                    temp_db,
                ],
                env=env,
                secrets_to_mask=(restore_conn.password,),
            )
            temp_db_created = True

            # 2. Restore backup archive into the temporary database only.
            _run_pg_command(
                build_pg_restore_command(
                    restore_conn,
                    dump_path,
                    target_database=temp_db,
                    pg_restore_bin=pg_restore_bin,
                ),
                env=env,
                secrets_to_mask=(restore_conn.password,),
            )

            # 3. Verify Alembic revision, schema tables, counts, and FK orphan queries.
            alembic_rev, found_tables, missing_tables, row_counts, orphan_counts = asyncio.run(
                inspect_restored_database(
                    restore_conn,
                    target_database=temp_db,
                    expected_alembic_revision=expected_alembic_revision,
                    expected_tables=expected_tables,
                )
            )
            has_orphans = any(count > 0 for count in orphan_counts.values())
            passed = not missing_tables and alembic_rev is not None and not has_orphans
            error_msg = None
            if missing_tables:
                error_msg = f"Missing restored tables: {', '.join(missing_tables)}"
            elif alembic_rev is None:
                error_msg = "alembic_version row is missing after restore."
            elif has_orphans:
                error_msg = f"Integrity check detected orphaned records: {orphan_counts}"

            pending_result = RestoreVerificationResult(
                passed=passed,
                dump_path=dump_path,
                temp_database=temp_db,
                alembic_revision=alembic_rev,
                tables_verified=found_tables,
                missing_tables=missing_tables,
                row_counts=row_counts,
                orphan_counts=orphan_counts,
                cleaned_up=False,
                error=error_msg,
            )
    finally:
        if temp_db_created:
            try:
                with pgpass_file_context(restore_conn, wildcard_database=True) as cleanup_pgpass:
                    cleanup_env = build_pg_env(pgpass_path=cleanup_pgpass, sslmode=restore_conn.sslmode)
                    _run_pg_command(
                        [
                            dropdb_bin,
                            "--if-exists",
                            "--force",
                            "--host",
                            restore_conn.host,
                            "--port",
                            str(restore_conn.port),
                            "--username",
                            restore_conn.username,
                            "--maintenance-db",
                            restore_conn.database,
                            temp_db,
                        ],
                        env=cleanup_env,
                        secrets_to_mask=(restore_conn.password,),
                    )
                    cleaned_up = True
            except Exception as exc:
                logger.error(
                    "Failed to remove temporary restore verification DB %s: %s",
                    temp_db,
                    redact_secrets(str(exc), restore_conn.password),
                )
        if temp_db_created and not cleaned_up:
            logger.warning("Temporary restore database %s requires manual cleanup.", temp_db)

    assert pending_result is not None
    return replace(pending_result, cleaned_up=cleaned_up)


def find_latest_backup(backup_dir: Path | str | None, *, allow_inside_repo: bool = False) -> Path:
    """Return the most recent timestamped backup file in backup_dir."""
    resolved = validate_backup_dir(backup_dir, allow_inside_repo=allow_inside_repo)
    candidates: list[tuple[datetime, Path]] = []
    for entry in resolved.iterdir():
        if entry.is_file():
            ts = _parse_backup_timestamp(entry.name)
            if ts is not None:
                candidates.append((ts, entry))
    if not candidates:
        raise BackupIntegrityError(f"No timestamped backups found in {resolved}")
    candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    return candidates[0][1]


def run_default_backup_from_settings() -> BackupResult:
    """Execute a verified backup using application settings."""
    return create_verified_backup(
        database_url=settings.database_url,
        backup_dir=settings.backup_dir,
        pg_bin_dir=settings.backup_pg_bin_dir,
    )
