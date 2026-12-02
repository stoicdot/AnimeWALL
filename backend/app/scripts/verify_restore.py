"""CLI entry point to verify a backup against an isolated DATABASE_RESTORE_TEST_URL."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

from app.core.config import settings
from app.services.db_backup import (
    BackupError,
    find_latest_backup,
    verify_backup_restore,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify AnimeWall PostgreSQL backup restoration into an isolated DB.")
    parser.add_argument("--backup-file", help="Path to a .dump backup file. Defaults to newest backup in BACKUP_DIR.")
    parser.add_argument("--backup-dir", default=settings.backup_dir, help="Backup directory to search when --backup-file is omitted.")
    parser.add_argument("--expected-revision", default=None, help="Expected Alembic revision string.")
    args = parser.parse_args(argv)

    try:
        dump_path = Path(args.backup_file) if args.backup_file else find_latest_backup(args.backup_dir)
        restore_url = (
            settings.database_restore_test_url.get_secret_value()
            if settings.database_restore_test_url is not None
            else None
        )
        result = verify_backup_restore(
            dump_path=dump_path,
            primary_database_url=settings.database_url,
            restore_test_url=restore_url,
            expected_alembic_revision=args.expected_revision,
            pg_bin_dir=settings.backup_pg_bin_dir,
        )
        verdict = "PASS" if result.passed else "FAIL"
        print(
            f"RESTORE_VERIFICATION {verdict} file={result.dump_path.name} "
            f"alembic_revision={result.alembic_revision} tables={len(result.tables_verified)} "
            f"cleaned_up={result.cleaned_up} row_counts={result.row_counts} orphan_counts={result.orphan_counts}"
        )
        if not result.passed:
            print(f"RESTORE_VERIFICATION_ERROR {result.error}", file=sys.stderr)
            return 1
        return 0
    except BackupError as exc:
        print(f"RESTORE_VERIFICATION FAIL error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
