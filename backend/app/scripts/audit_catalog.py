"""Read-only CLI to audit catalog readiness, test data separation, and demo showcase gating."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys

from app.database import dispose_database, get_session_factory
from app.services.catalog_audit import (
    DEFAULT_MIN_VERIFIED_WALLPAPERS,
    CatalogAuditReport,
    run_catalog_audit,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _format_human_summary(report: CatalogAuditReport) -> str:
    lines = [
        f"CATALOG_AUDIT audited_at={report.audited_at}",
        (
            "SUMMARY "
            f"non_deleted={report.total_non_deleted_wallpapers} "
            f"verified_production={report.verified_production_count} "
            f"published_incomplete={report.published_incomplete_count} "
            f"pending_non_test={report.pending_non_test_count} "
            f"test_wallpapers={report.test_wallpaper_count} "
            f"published_test_wallpapers={report.published_test_wallpaper_count} "
            f"active_test_collections={report.active_test_collection_count}"
        ),
        (
            "DEMO_SHOWCASE "
            f"can_disable={report.demo_showcase_can_disable} "
            f"recommended_show_demo_showcase={report.recommended_show_demo_showcase} "
            f"threshold={report.min_verified_wallpapers}"
        ),
        (
            "USER_DATA_TO_PRESERVE "
            f"users={report.user_engagement.users_count} "
            f"active_categories={report.user_engagement.active_categories_count} "
            f"favorites={report.user_engagement.favorites_count} "
            f"downloads={report.user_engagement.downloads_count} "
            f"newsletter={report.user_engagement.newsletter_subscribers_count} "
            f"pending_non_test_submissions={report.user_engagement.pending_non_test_submissions_count}"
        ),
    ]
    if report.frontend_showcase is not None:
        fs = report.frontend_showcase
        lines.append(
            "FRONTEND_SHOWCASE "
            f"unsplash_urls={fs.unsplash_url_count} "
            f"unique_unsplash_urls={fs.unsplash_unique_url_count} "
            f"demo_categories={fs.demo_categories_count} "
            f"demo_collections={fs.demo_collections_count} "
            f"demo_wallpapers={fs.demo_wallpapers_count} "
            f"config_js={fs.config_js_show_demo_showcase} "
            f"config_example={fs.config_example_show_demo_showcase}"
        )
    if report.readiness_blockers:
        lines.append("READINESS_BLOCKERS:")
        for blocker in report.readiness_blockers:
            lines.append(f"  - {blocker}")
    if report.wallpapers:
        lines.append("WALLPAPERS:")
        for item in report.wallpapers:
            lines.append(
                f"  - {item.public_id} | title={item.title!r} | class={item.classification} "
                f"| status={item.submission_status} active={item.is_active} "
                f"| rights_display={item.display_rights_allowed} rights_dl={item.download_rights_allowed} "
                f"| missing_variants={list(item.missing_variants)} "
                f"| missing_sha={list(item.missing_checksum_variants)}"
            )
    if report.collections:
        lines.append("COLLECTIONS:")
        for coll in report.collections:
            lines.append(
                f"  - {coll.slug} | title={coll.title!r} | class={coll.classification} "
                f"| active={coll.is_active} items={coll.item_count}"
            )
    if report.cleanup_plan:
        lines.append("RECOMMENDED_CLEANUP_PLAN (DRY-RUN, ZERO MUTATIONS EXECUTED):")
        for step in report.cleanup_plan:
            lines.append(
                f"  - [{step.phase}] {step.target_type}:{step.target_id} -> {step.action}"
            )
    return "\n".join(lines)


async def _execute_audit(
    *,
    min_verified_wallpapers: int,
    repo_root: Path | None,
) -> CatalogAuditReport:
    factory = get_session_factory()
    try:
        async with factory() as session:
            return await run_catalog_audit(
                session,
                repo_root=repo_root,
                min_verified_wallpapers=min_verified_wallpapers,
            )
    finally:
        await dispose_database()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only AnimeWall Public Beta catalog & demo showcase readiness audit.",
    )
    parser.add_argument(
        "--min-verified",
        type=int,
        default=DEFAULT_MIN_VERIFIED_WALLPAPERS,
        help="Minimum verified non-test live wallpapers needed before disabling demo showcase.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON report instead of summary lines.",
    )
    parser.add_argument(
        "--fail-if-not-ready",
        action="store_true",
        help="Exit non-zero when catalog is not ready to disable demo showcase.",
    )
    args = parser.parse_args(argv)

    try:
        report = asyncio.run(
            _execute_audit(
                min_verified_wallpapers=args.min_verified,
                repo_root=REPO_ROOT,
            )
        )
    except Exception as exc:
        print(f"CATALOG_AUDIT_FAILED error={type(exc).__name__}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(_format_human_summary(report))

    if args.fail_if_not_ready and not report.demo_showcase_can_disable:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
