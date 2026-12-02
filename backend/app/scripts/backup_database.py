"""CLI entry point to create a verified PostgreSQL backup and run retention cleanup."""
from __future__ import annotations

import argparse
import sys

from app.core.config import settings
from app.core.logging import configure_logging
from app.core.monitoring import capture_operational_error
from app.services.db_backup import (
    BackupError,
    cleanup_expired_backups,
    create_verified_backup,
)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description="Create a verified PostgreSQL custom-format backup for AnimeWall.")
    parser.add_argument("--backup-dir", default=settings.backup_dir, help="Destination directory outside Git repository.")
    parser.add_argument("--skip-cleanup", action="store_true", help="Do not run retention cleanup after backup.")
    parser.add_argument("--retention-days", type=int, default=settings.backup_retention_days, help="Max backup age in days.")
    parser.add_argument("--min-keep", type=int, default=settings.backup_retention_min_count, help="Minimum recent backups to always retain.")
    args = parser.parse_args(argv)

    try:
        result = create_verified_backup(
            database_url=settings.database_url,
            backup_dir=args.backup_dir,
            pg_bin_dir=settings.backup_pg_bin_dir,
        )
        print(
            f"BACKUP_VERIFIED file={result.dump_path} size_bytes={result.size_bytes} "
            f"sha256={result.checksum_sha256} toc_entries={result.toc_entries}"
        )
        if not args.skip_cleanup:
            retention = cleanup_expired_backups(
                backup_dir=result.dump_path.parent,
                retention_days=args.retention_days,
                min_keep_count=args.min_keep,
            )
            print(
                f"RETENTION_CLEANUP scanned={retention.scanned} kept={retention.kept} deleted={len(retention.deleted)}"
            )
        return 0
    except BackupError as exc:
        capture_operational_error(
            "backup.execution_failed",
            "Scheduled PostgreSQL backup failed.",
            severity="critical",
            exc=exc,
        )
        print(f"BACKUP_FAILED error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
