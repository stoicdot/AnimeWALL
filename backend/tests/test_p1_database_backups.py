"""Regression tests for P1.2: PostgreSQL Backup, Security, Retention, and Restore Verification."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import Settings
from app.services.db_backup import (
    BACKUP_FILENAME_PREFIX,
    CORE_REQUIRED_TABLES,
    BackupConfigurationError,
    BackupExecutionError,
    BackupIntegrityError,
    RestoreSafetyError,
    assert_safe_restore_target,
    build_pg_dump_command,
    build_pg_env,
    build_pg_restore_command,
    cleanup_expired_backups,
    compute_file_sha256,
    create_verified_backup,
    parse_pg_connection_params,
    pgpass_file_context,
    redact_secrets,
    sanitize_pg_url,
    validate_backup_dir,
    verify_backup_archive,
    verify_backup_restore,
)
from app.scripts import backup_database, cleanup_backups, verify_restore

REPO_ROOT = Path(__file__).resolve().parents[2]
_FAKE_TOC_ALL_TABLES = "\n".join(
    f"100; 0 1000 TABLE DATA public {table} owner" for table in CORE_REQUIRED_TABLES
)


def _dummy_proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["pg_tool"], returncode=returncode, stdout=stdout, stderr=stderr)


def test_backup_command_omits_passwords_and_pgpass_cleans_up():
    secret_pw = "UltraSecret!P@ss:123\\xyz"
    from urllib.parse import quote

    db_url = f"postgresql+asyncpg://animewall_app:{quote(secret_pw, safe='')}@db.internal:5433/animewall_prod?sslmode=require"
    conn = parse_pg_connection_params(db_url)
    assert conn.host == "db.internal"
    assert conn.port == 5433
    assert conn.database == "animewall_prod"
    assert conn.username == "animewall_app"
    assert conn.password == secret_pw
    assert conn.sslmode == "require"

    dump_cmd = build_pg_dump_command(conn, Path("/tmp/test.dump"), pg_dump_bin="pg_dump")
    assert "--format=custom" in dump_cmd
    assert "--no-owner" in dump_cmd
    assert "--no-privileges" in dump_cmd
    assert secret_pw not in " ".join(dump_cmd)
    assert "://" not in " ".join(dump_cmd)

    restore_cmd = build_pg_restore_command(conn, Path("/tmp/test.dump"), target_database="temp_db", pg_restore_bin="pg_restore")
    assert secret_pw not in " ".join(restore_cmd)
    assert "://" not in " ".join(restore_cmd)

    created_pgpass: Path | None = None
    with pgpass_file_context(conn) as pgpass_path:
        created_pgpass = pgpass_path
        assert pgpass_path.is_file()
        content = pgpass_path.read_text(encoding="utf-8")
        assert r"db.internal:5433:animewall_prod:animewall_app:UltraSecret!P@ss\:123\\xyz" in content
        env = build_pg_env(pgpass_path=pgpass_path, sslmode=conn.sslmode)
        assert env["PGPASSFILE"] == str(pgpass_path)
        assert env["PGSSLMODE"] == "require"
        assert "PGPASSWORD" not in env
        assert "DATABASE_URL" not in env
        assert secret_pw not in "".join(env.values())

    assert created_pgpass is not None
    assert not created_pgpass.exists()


def test_credential_redaction_masks_urls_and_passwords():
    secret = "TopSecret#9876"
    raw = f"pg_dump failed for postgresql+asyncpg://appuser:{secret}@prod-db.local:5432/animewall (pw={secret})"
    redacted = redact_secrets(raw, secret)
    assert secret not in redacted
    assert "appuser:***@prod-db.local:5432/animewall" in redacted

    sanitized = sanitize_pg_url(f"postgresql://admin:{secret}@10.0.0.5:5432/animewall")
    assert secret not in sanitized
    assert sanitized == "postgresql://admin:***@10.0.0.5:5432/animewall"


def test_create_verified_backup_checksum_and_integrity_and_no_overwrite(tmp_path):
    now = datetime(2026, 12, 2, 2, 30, 0, tzinfo=timezone.utc)
    fake_payload = b"PGDMP-custom-archive-bytes-for-test"
    observed_cmds: list[list[str]] = []

    def _fake_run(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        observed_cmds.append(list(cmd))
        exe = Path(cmd[0]).name
        if exe.startswith("pg_dump"):
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(fake_payload)
            return _dummy_proc(0)
        if exe.startswith("pg_restore") and "--list" in cmd:
            return _dummy_proc(0, stdout=_FAKE_TOC_ALL_TABLES)
        raise AssertionError(f"Unexpected command: {cmd}")

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_fake_run),
    ):
        res = create_verified_backup(
            database_url="postgresql+asyncpg://u:SuperSecret99@127.0.0.1:5432/animewall_db",
            backup_dir=tmp_path,
            allow_inside_repo=False,
            now=now,
        )
        assert res.dump_path.is_file()
        assert res.sha256_path.is_file()
        expected_sha = hashlib.sha256(fake_payload).hexdigest()
        assert res.checksum_sha256 == expected_sha
        assert res.size_bytes == len(fake_payload)
        assert compute_file_sha256(res.dump_path) == expected_sha
        assert len(observed_cmds) == 2

        # Archive passes verify_backup_archive
        chk = verify_backup_archive(res.dump_path)
        assert chk.checksum_sha256 == expected_sha
        assert set(CORE_REQUIRED_TABLES).issubset(set(chk.tables_found))

        # Re-running with identical timestamp never overwrites existing valid backup
        with pytest.raises(BackupIntegrityError, match="overwrite"):
            create_verified_backup(
                database_url="postgresql+asyncpg://u:SuperSecret99@127.0.0.1:5432/animewall_db",
                backup_dir=tmp_path,
                now=now,
            )

        # Tampered backup triggers SHA-256 integrity failure
        res.dump_path.write_bytes(b"corrupted-bytes")
        with pytest.raises(BackupIntegrityError, match="checksum mismatch"):
            verify_backup_archive(res.dump_path)


def test_backup_directory_rejects_git_repo_path():
    inside_repo = REPO_ROOT / "backend" / "backups"
    with pytest.raises(BackupConfigurationError, match="inside the Git repository"):
        validate_backup_dir(inside_repo, repo_root=REPO_ROOT)


def test_backup_failure_cleans_temp_files_and_masks_credentials(tmp_path):
    secret = "SecretDbPass!444"
    now = datetime(2026, 12, 2, 4, 0, 0, tzinfo=timezone.utc)

    def _failing_pg_dump(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        if Path(cmd[0]).name.startswith("pg_dump"):
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(b"partial-incomplete")
            return _dummy_proc(1, stderr=f"connection failed for {secret}")
        return _dummy_proc(0)

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_failing_pg_dump),
    ):
        with pytest.raises(BackupExecutionError) as exc_info:
            create_verified_backup(
                database_url=f"postgresql+asyncpg://u:{secret}@127.0.0.1:5432/animewall_db",
                backup_dir=tmp_path,
                now=now,
            )

    assert secret not in str(exc_info.value)
    assert list(tmp_path.iterdir()) == []

    # Incomplete TOC missing required tables fails verification and deletes temp file
    def _incomplete_toc(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        if Path(cmd[0]).name.startswith("pg_dump"):
            out_idx = cmd.index("--file") + 1
            Path(cmd[out_idx]).write_bytes(b"PGDMP-partial-toc")
            return _dummy_proc(0)
        return _dummy_proc(0, stdout="1; 0 1 TABLE DATA public users owner\n")

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_incomplete_toc),
    ):
        with pytest.raises(BackupIntegrityError, match="missing required tables"):
            create_verified_backup(
                database_url=f"postgresql+asyncpg://u:{secret}@127.0.0.1:5432/animewall_db",
                backup_dir=tmp_path,
                now=now,
            )
    assert list(tmp_path.iterdir()) == []


def test_retention_cleanup_deletes_expired_only_beyond_min_keep(tmp_path):
    now = datetime(2026, 12, 20, 3, 0, 0, tzinfo=timezone.utc)
    # Create 4 backups: 20d old, 16d old, 15d old (kept via min_keep=2?), 2d old -> use min_keep=2, retention=14
    ages_days = [20, 18, 16, 2]
    created: list[Path] = []
    for days in ages_days:
        ts = (now - timedelta(days=days)).strftime("%Y%m%dT%H%M%SZ")
        dump = tmp_path / f"{BACKUP_FILENAME_PREFIX}{ts}.dump"
        sha = tmp_path / f"{dump.name}.sha256"
        dump.write_bytes(b"dummy")
        sha.write_text("0" * 64 + f"  {dump.name}\n", encoding="utf-8")
        created.append(dump)

    unrelated = tmp_path / "README_KEEP.txt"
    unrelated.write_text("keep", encoding="utf-8")

    # Dry run first
    dry = cleanup_expired_backups(backup_dir=tmp_path, retention_days=14, min_keep_count=2, dry_run=True, now=now)
    assert dry.scanned == 4
    assert dry.kept == 2
    assert len(dry.deleted) == 2
    assert all(p.exists() for p in created)

    # Real cleanup: keeps newest 2 (2d old and 16d old due to min_keep_count=2), deletes 18d and 20d + their .sha256
    real = cleanup_expired_backups(backup_dir=tmp_path, retention_days=14, min_keep_count=2, dry_run=False, now=now)
    assert real.scanned == 4
    assert real.kept == 2
    assert set(real.deleted) == {created[0], created[1]}
    assert not created[0].exists()
    assert not (tmp_path / f"{created[0].name}.sha256").exists()
    assert not created[1].exists()
    assert created[2].exists()
    assert created[3].exists()
    assert unrelated.exists()


def test_restore_target_safety_rejects_primary_and_system_databases():
    primary = "postgresql+asyncpg://app:pw@localhost:5432/animewall_db"

    # Missing target
    with pytest.raises(RestoreSafetyError, match="DATABASE_RESTORE_TEST_URL"):
        assert_safe_restore_target(primary, None)

    # Identical target across loopback aliases (localhost vs 127.0.0.1 vs ::1)
    with pytest.raises(RestoreSafetyError, match="primary DATABASE_URL"):
        assert_safe_restore_target(primary, "postgresql+asyncpg://other:pw@127.0.0.1:5432/animewall_db")

    with pytest.raises(RestoreSafetyError, match="primary DATABASE_URL"):
        assert_safe_restore_target(primary, "postgresql+asyncpg://other:pw@[::1]:5432/ANIMEWALL_DB")

    # Reserved PostgreSQL system DB rejected
    with pytest.raises(RestoreSafetyError, match="system database"):
        assert_safe_restore_target(primary, "postgresql+asyncpg://restore:pw@127.0.0.1:5432/postgres")

    # Separate isolated database passes safety check
    _, restore_conn = assert_safe_restore_target(
        primary,
        "postgresql+asyncpg://restore:pw@127.0.0.1:5432/animewall_restore_sandbox",
    )
    assert restore_conn.database == "animewall_restore_sandbox"


def test_isolated_restore_verification_creates_restores_inspects_and_drops_temp_db(tmp_path):
    dump_path = tmp_path / f"{BACKUP_FILENAME_PREFIX}20261202T023000Z.dump"
    payload = b"PGDMP-valid-restore-bytes"
    dump_path.write_bytes(payload)
    sha_path = tmp_path / f"{dump_path.name}.sha256"
    sha_path.write_text(f"{hashlib.sha256(payload).hexdigest()}  {dump_path.name}\n", encoding="utf-8")

    commands: list[tuple[str, list[str]]] = []

    def _fake_restore_run(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        exe = Path(cmd[0]).name
        commands.append((exe, list(cmd)))
        if exe == "pg_restore" and "--list" in cmd:
            return _dummy_proc(0, stdout=_FAKE_TOC_ALL_TABLES)
        return _dummy_proc(0)

    mock_inspect = AsyncMock(
        return_value=(
            "20261118_animewall_features",
            CORE_REQUIRED_TABLES,
            (),
            {"users": 5, "categories": 8, "wallpapers": 3},
            {"wallpapers_without_category": 0, "assets_without_wallpaper": 0, "rights_without_wallpaper": 0},
        )
    )

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_fake_restore_run),
        patch("app.services.db_backup.inspect_restored_database", mock_inspect),
    ):
        result = verify_backup_restore(
            dump_path=dump_path,
            primary_database_url="postgresql+asyncpg://app:pw1@127.0.0.1:5432/animewall_db",
            restore_test_url="postgresql+asyncpg://restore:pw2@127.0.0.1:5432/animewall_restore_sandbox",
            expected_alembic_revision="20261118_animewall_features",
        )

    assert result.passed is True
    assert result.cleaned_up is True
    assert result.alembic_revision == "20261118_animewall_features"
    assert result.temp_database.startswith("animewall_restore_check_")
    assert result.row_counts == {"users": 5, "categories": 8, "wallpapers": 3}

    exes = [item[0] for item in commands]
    assert exes == ["pg_restore", "createdb", "pg_restore", "dropdb"]
    # dropdb targeted ONLY the generated temp DB name
    assert result.temp_database in commands[-1][1]
    assert "animewall_db" not in " ".join(" ".join(c[1]) for c in commands)


def test_cli_entrypoints_and_settings_and_deployment_artifacts(tmp_path):
    # Settings validator accepts postgres URL on database_restore_test_url cleanly
    cfg = Settings(
        database_url="postgresql+asyncpg://u:p@127.0.0.1:5432/animewall_db",
        database_restore_test_url="postgres://u:p@127.0.0.1:5432/animewall_restore",
        backup_retention_days=14,
        backup_retention_min_count=7,
    )
    assert cfg.database_restore_test_url.get_secret_value().startswith("postgresql+asyncpg://")

    # CLI scripts exit cleanly on mocked workflow
    with patch("app.scripts.cleanup_backups.cleanup_expired_backups") as mock_cleanup:
        mock_cleanup.return_value = type("Res", (), {"dry_run": True, "scanned": 2, "kept": 2, "deleted": ()})()
        assert cleanup_backups.main(["--backup-dir", str(tmp_path), "--dry-run"]) == 0

    with patch("app.scripts.verify_restore.find_latest_backup", side_effect=BackupIntegrityError("No backups")):
        assert verify_restore.main(["--backup-dir", str(tmp_path)]) == 1

    # Deployment files and gitignore coverage exist cleanly
    assert (REPO_ROOT / "deploy" / "backup" / "animewall-backup.service").is_file()
    assert (REPO_ROOT / "deploy" / "backup" / "animewall-backup.timer").is_file()
    assert (REPO_ROOT / "deploy" / "backup" / "animewall-backup.cron").is_file()
    assert (REPO_ROOT / "deploy" / "backup" / "RECOVERY.md").is_file()

    root_ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    backend_ignore = (REPO_ROOT / "backend" / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("backups/", "*.dump", "*.dump.sha256", ".pgpass"):
        assert pattern in root_ignore
        assert pattern in backend_ignore
