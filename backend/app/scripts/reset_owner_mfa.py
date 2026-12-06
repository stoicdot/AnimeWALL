"""Controlled CLI to reset a locked-out Owner's MFA credentials cleanly with audit logging."""
from __future__ import annotations

import argparse
import asyncio
import sys
from uuid import UUID

from app.core.logging import configure_logging
from app.database import dispose_database, get_session_factory
from app.models.user import User
from app.services.mfa import reset_user_mfa


async def _run(*, user_id: UUID, reason: str) -> int:
    factory = get_session_factory()
    try:
        async with factory() as session:
            user = await session.get(User, user_id)
            if user is None:
                print("MFA_RESET_FAILED error='Target user UUID not found'", file=sys.stderr)
                return 1
            if user.role != "owner":
                print("MFA_RESET_FAILED error='CLI reset is restricted to Owner accounts'", file=sys.stderr)
                return 1
            audit = await reset_user_mfa(
                session,
                actor=user,
                actor_role="system_recovery",
                target=user,
                reason=reason,
                request_id="reset_owner_mfa",
            )
            await session.commit()
            print(
                f"OWNER_MFA_RESET user_id={user.id} token_version={user.token_version} "
                f"mfa_enabled={user.mfa_enabled} audit_log_id={audit.id}"
            )
            return 0
    finally:
        await dispose_database()


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Reset Owner MFA secrets by verified UUID without exposing secrets; forces re-enrollment on login.",
    )
    parser.add_argument("--user-id", required=True, help="Verified UUID of the Owner account.")
    parser.add_argument("--confirm", action="store_true", help="Explicit confirmation flag.")
    parser.add_argument("--reason", required=True, help="Audit reason for Owner MFA recovery reset.")
    args = parser.parse_args(argv)

    if not args.confirm:
        print("MFA_RESET_ABORTED error='--confirm is required'", file=sys.stderr)
        return 2
    try:
        target_uuid = UUID(args.user_id)
    except ValueError:
        print("MFA_RESET_ABORTED error='--user-id must be a valid UUID'", file=sys.stderr)
        return 2

    return asyncio.run(_run(user_id=target_uuid, reason=args.reason))


if __name__ == "__main__":
    raise SystemExit(main())
