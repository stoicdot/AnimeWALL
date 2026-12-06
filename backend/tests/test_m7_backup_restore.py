"""Regression tests for Milestone 7.3: M1-M4 backup coverage, archive completeness, and restore checks."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock, patch

import pytest

import app.models  # noqa: F401
from app.database import Base
from app.services.db_backup import (
    BACKUP_FILENAME_PREFIX,
    CORE_REQUIRED_TABLES,
    REPRESENTATIVE_COUNT_TABLES,
    BackupIntegrityError,
    create_verified_backup,
    inspect_restored_database,
    verify_backup_archive,
    verify_backup_restore,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CURRENT_MIGRATION_HEAD = "20261204_m4_granular_rbac"


def _dummy_proc(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=["pg_tool"], returncode=returncode, stdout=stdout, stderr=stderr)


def _full_realistic_toc(
    tables: tuple[str, ...] = CORE_REQUIRED_TABLES,
    *,
    declared_entries: int | None = None,
    schema_tables: tuple[str, ...] | None = None,
) -> str:
    ddl_tables = tables if schema_tables is None else schema_tables
    lines = [f"200; 1259 1000 TABLE public {tbl} animewall_app" for tbl in ddl_tables]
    lines.extend(f"500; 0 1000 TABLE DATA public {tbl} animewall_app" for tbl in tables)
    total = len(lines) if declared_entries is None else declared_entries
    header = f";\n;     TOC Entries: {total}\n;\n"
    return header + "\n".join(lines) + "\n"


def _write_archive_pair(directory: Path, name: str, payload: bytes, *, sha_override: str | None = None) -> Path:
    dump_path = directory / name
    dump_path.write_bytes(payload)
    digest = sha_override if sha_override is not None else hashlib.sha256(payload).hexdigest()
    sha_path = directory / f"{name}.sha256"
    sha_path.write_text(f"{digest}  {name}\n", encoding="utf-8")
    return dump_path


def test_core_required_tables_match_current_orm_schema_and_recovery_docs():
    model_tables = set(Base.metadata.tables.keys()) | {"alembic_version"}
    assert set(CORE_REQUIRED_TABLES) == model_tables

    for critical_table in (
        "users",
        "user_sessions",
        "admin_audit_logs",
        "user_mfa_recovery_codes",
        "user_permission_overrides",
        "wallpapers",
        "wallpaper_assets",
        "wallpaper_rights",
    ):
        assert critical_table in CORE_REQUIRED_TABLES
        assert critical_table in REPRESENTATIVE_COUNT_TABLES

    recovery_md = (REPO_ROOT / "deploy" / "backup" / "RECOVERY.md").read_text(encoding="utf-8")
    assert CURRENT_MIGRATION_HEAD in recovery_md
    assert "20261118_animewall_features" not in recovery_md


@pytest.mark.parametrize(
    "omitted_table",
    [
        "users",
        "user_sessions",
        "admin_audit_logs",
        "user_mfa_recovery_codes",
        "user_permission_overrides",
        "wallpaper_rights",
    ],
)
def test_missing_required_table_in_toc_fails_verification_and_backup_creation(tmp_path: Path, omitted_table: str):
    subset = tuple(t for t in CORE_REQUIRED_TABLES if t != omitted_table)
    partial_toc = _full_realistic_toc(subset)
    dump_path = _write_archive_pair(tmp_path, f"{BACKUP_FILENAME_PREFIX}20261205T000000Z.dump", b"PGDMP-partial")

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", return_value=_dummy_proc(0, stdout=partial_toc)),
    ):
        with pytest.raises(BackupIntegrityError, match=omitted_table):
            verify_backup_archive(dump_path)

    def _fake_dump_and_list(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        if Path(cmd[0]).name.startswith("pg_dump"):
            Path(cmd[cmd.index("--file") + 1]).write_bytes(b"PGDMP-incomplete")
            return _dummy_proc(0)
        return _dummy_proc(0, stdout=partial_toc)

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_fake_dump_and_list),
    ):
        with pytest.raises(BackupIntegrityError, match=omitted_table):
            create_verified_backup(
                database_url="postgresql+asyncpg://u:Pass123@127.0.0.1:5432/animewall_db",
                backup_dir=tmp_path / "new",
                now=datetime(2026, 12, 5, 1, 0, 0, tzinfo=timezone.utc),
            )


def test_incomplete_archive_cases_raise_integrity_error(tmp_path: Path):
    # 1. Missing PGDMP magic header (e.g., plain text or truncated header)
    bad_magic = _write_archive_pair(tmp_path, f"{BACKUP_FILENAME_PREFIX}20261205T000100Z.dump", b"NOTPGDMP")
    with pytest.raises(BackupIntegrityError, match="PGDMP"):
        verify_backup_archive(bad_magic)

    # 2. Schema-only dump (missing TABLE DATA entries) fails incomplete TOC validation
    valid_magic = _write_archive_pair(tmp_path, f"{BACKUP_FILENAME_PREFIX}20261205T000200Z.dump", b"PGDMP-trunc")
    schema_only_toc = "\n".join(f"200; 1259 1000 TABLE public {tbl} animewall_app" for tbl in CORE_REQUIRED_TABLES)
    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", return_value=_dummy_proc(0, stdout=schema_only_toc)),
    ):
        with pytest.raises(BackupIntegrityError, match="missing required tables"):
            verify_backup_archive(valid_magic)

    # 3. Schema DDL missing a required table while TABLE DATA lists exist
    missing_ddl_toc = _full_realistic_toc(
        CORE_REQUIRED_TABLES,
        schema_tables=tuple(t for t in CORE_REQUIRED_TABLES if t != "admin_audit_logs"),
    )
    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", return_value=_dummy_proc(0, stdout=missing_ddl_toc)),
    ):
        with pytest.raises(BackupIntegrityError, match="missing required schema"):
            verify_backup_archive(valid_magic)

    # 4. pg_restore --list fails on truncated custom-format stream
    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", return_value=_dummy_proc(1, stderr="unexpected end of file")),
    ):
        with pytest.raises(BackupIntegrityError, match="Incomplete or corrupt"):
            verify_backup_archive(valid_magic)


def test_checksum_mismatch_and_malformed_sha256_fail(tmp_path: Path):
    dump_path = _write_archive_pair(
        tmp_path,
        f"{BACKUP_FILENAME_PREFIX}20261205T000300Z.dump",
        b"PGDMP-bytes",
        sha_override="0" * 64,
    )
    with pytest.raises(BackupIntegrityError, match="checksum mismatch"):
        verify_backup_archive(dump_path)

    sha_file = tmp_path / f"{dump_path.name}.sha256"
    sha_file.write_text("not-a-sha256\n", encoding="utf-8")
    with pytest.raises(BackupIntegrityError, match="checksum mismatch"):
        verify_backup_archive(dump_path)


def test_restore_revision_mismatch_fails_and_drops_temp_db(tmp_path: Path):
    dump_path = _write_archive_pair(tmp_path, f"{BACKUP_FILENAME_PREFIX}20261205T000400Z.dump", b"PGDMP-rev")
    toc = _full_realistic_toc(CORE_REQUIRED_TABLES)
    commands: list[tuple[str, list[str]]] = []

    def _fake_run(cmd, env=None, capture_output=True, text=True, timeout=300, check=False):
        exe = Path(cmd[0]).name
        commands.append((exe, list(cmd)))
        if exe == "pg_restore" and "--list" in cmd:
            return _dummy_proc(0, stdout=toc)
        return _dummy_proc(0)

    class _FakeConn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, stmt):
            sql = str(stmt)
            if "pg_catalog.pg_tables" in sql:
                return type("R", (), {"all": lambda _s: [(t,) for t in CORE_REQUIRED_TABLES]})()
            if "alembic_version" in sql:
                return type("R", (), {"first": lambda _s: ("20261118_animewall_features",)})()
            raise AssertionError(f"Unexpected SQL: {sql}")

    class _FakeEngine:
        def connect(self):
            return _FakeConn()

        async def dispose(self):
            return None

    with (
        patch("app.services.db_backup.resolve_pg_tool", side_effect=lambda name, bin_dir=None: name),
        patch("app.services.db_backup.subprocess.run", side_effect=_fake_run),
        patch("app.services.db_backup.create_async_engine", return_value=_FakeEngine()),
    ):
        with pytest.raises(BackupIntegrityError, match=CURRENT_MIGRATION_HEAD):
            verify_backup_restore(
                dump_path=dump_path,
                primary_database_url="postgresql+asyncpg://app:pw1@127.0.0.1:5432/animewall_db",
                restore_test_url="postgresql+asyncpg://restore:pw2@127.0.0.1:5432/animewall_restore_sandbox",
                expected_alembic_revision=CURRENT_MIGRATION_HEAD,
            )

    # Even when revision validation fails, the ephemeral temp DB must still be dropped.
    assert [exe for exe, _ in commands] == ["pg_restore", "createdb", "pg_restore", "dropdb"]


@pytest.mark.asyncio
async def test_inspect_restored_database_verifies_current_revision_and_m1_m4_invariants():
    executed_sql: list[str] = []

    class _FakeConn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def execute(self, stmt):
            sql = str(stmt)
            executed_sql.append(sql)
            if "pg_catalog.pg_tables" in sql:
                return type("R", (), {"all": lambda _s: [(t,) for t in CORE_REQUIRED_TABLES]})()
            if "alembic_version" in sql:
                return type("R", (), {"first": lambda _s: (CURRENT_MIGRATION_HEAD,)})()
            raise AssertionError(f"Unexpected execute SQL: {sql}")

        async def scalar(self, stmt):
            sql = str(stmt)
            executed_sql.append(sql)
            if sql.startswith("SELECT COUNT(*) FROM \""):
                return 3
            return 0

    class _FakeEngine:
        def connect(self):
            return _FakeConn()

        async def dispose(self):
            return None

    from app.services.db_backup import parse_pg_connection_params

    restore_conn = parse_pg_connection_params("postgresql+asyncpg://restore:pw@127.0.0.1:5432/animewall_restore_sandbox")
    with patch("app.services.db_backup.create_async_engine", return_value=_FakeEngine()):
        rev, found, missing, counts, orphans = await inspect_restored_database(
            restore_conn,
            target_database="animewall_restore_check_test",
            expected_alembic_revision=CURRENT_MIGRATION_HEAD,
        )

    assert rev == CURRENT_MIGRATION_HEAD
    assert missing == ()
    assert set(CORE_REQUIRED_TABLES).issubset(set(found))
    assert "user_sessions" in counts
    assert "admin_audit_logs" in counts
    assert "user_mfa_recovery_codes" in counts
    assert "user_permission_overrides" in counts
    assert orphans == {
        "wallpapers_without_category": 0,
        "assets_without_wallpaper": 0,
        "rights_without_wallpaper": 0,
        "sessions_without_user": 0,
        "recovery_codes_without_user": 0,
        "permission_overrides_without_user": 0,
        "users_invalid_role": 0,
    }
