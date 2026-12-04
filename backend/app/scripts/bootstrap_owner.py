"""Controlled CLI to bootstrap the founder account as Owner by verified UUID."""
from __future__ import annotations

import argparse
import asyncio
import sys
from uuid import UUID

from app.core.exceptions import APIError
from app.core.logging import configure_logging
from app.database import dispose_database, get_session_factory
from app.services.rbac import bootstrap_owner_account


async def _run(*, user_id: UUID, reason: str, allow_additional: bool) -> int:
    factory = get_session_factory()
    try:
        async with factory() as session:
            user, audit = await bootstrap_owner_account(
                session,
                user_id=user_id,
                reason=reason,
                allow_additional=allow_additional,
            )
            if audit is None:
                print(f"OWNER_ALREADY_ACTIVE user_id={user.id} role={user.role}")
            else:
                print(
                    f"OWNER_BOOTSTRAPPED user_id={user.id} role={user.role} "
                    f"token_version={user.token_version} audit_log_id={audit.id}"
                )
            return 0
    finally:
        await dispose_database()


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Explicitly promote an existing active admin UUID to Owner (never matches username/email).",
    )
    parser.add_argument("--user-id", required=True, help="Verified UUID of the target active admin account.")
    parser.add_argument("--confirm", action="store_true", help="Explicit confirmation flag required to execute.")
    parser.add_argument("--reason", default="Initial founder Owner bootstrap", help="Audit log reason.")
    parser.add_argument(
        "--allow-additional",
        action="store_true",
        help="Allow bootstrapping when an active owner already exists.",
    )
    args = parser.parse_args(argv)

    if not args.confirm:
        print("BOOTSTRAP_ABORTED error='--confirm is required'", file=sys.stderr)
        return 2
    try:
        target_uuid = UUID(args.user_id)
    except ValueError:
        print("BOOTSTRAP_ABORTED error='--user-id must be a valid UUID'", file=sys.stderr)
        return 2

    try:
        return asyncio.run(
            _run(
                user_id=target_uuid,
                reason=args.reason,
                allow_additional=args.allow_additional,
            )
        )
    except APIError as exc:
        print(f"BOOTSTRAP_FAILED code={exc.code} message={exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
