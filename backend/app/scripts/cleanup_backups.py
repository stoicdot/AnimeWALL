"""CLI entry point for PostgreSQL backup retention cleanup."""
from __future__ import annotations

import argparse
import sys

from app.core.config import settings
from app.services.db_backup import BackupError, cleanup_expired_backups


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clean up expired PostgreSQL backup archives beyond retention window.")
    parser.add_argument("--backup-dir", default=settings.backup_dir, help="Backup directory path outside Git repo.")
    parser.add_argument("--retention-days", type=int, default=settings.backup_retention_days, help="Delete backups older than N days.")
    parser.add_argument("--min-keep", type=int, default=settings.backup_retention_min_count, help="Always keep at least N recent backups.")
    parser.add_argument("--dry-run", action="store_true", help="Report files eligible for removal without deleting them.")
    args = parser.parse_args(argv)

    try:
        result = cleanup_expired_backups(
            backup_dir=args.backup_dir,
            retention_days=args.retention_days,
            min_keep_count=args.min_keep,
            dry_run=args.dry_run,
        )
        print(
            f"RETENTION_CLEANUP dry_run={result.dry_run} scanned={result.scanned} "
            f"kept={result.kept} deleted={len(result.deleted)}"
        )
        return 0
    except BackupError as exc:
        print(f"RETENTION_CLEANUP_FAILED error={exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
