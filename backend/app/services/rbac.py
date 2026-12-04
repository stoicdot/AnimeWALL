"""Role-based privilege enforcement, owner protection, session revocation, and security audit logging."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.core.logging import get_current_request_id, redact_log_text, sanitize_log_dict, sanitize_request_id
from app.models.audit_log import AdminAuditLog
from app.models.session import UserSession
from app.models.user import User

logger = logging.getLogger("app.security")

UserRole = Literal["user", "support", "sub_admin", "admin", "owner"]

VALID_ROLES: tuple[str, ...] = ("user", "support", "sub_admin", "admin", "owner")
PRIVILEGED_ROLES: frozenset[str] = frozenset({"support", "sub_admin", "admin", "owner"})
ADMIN_ACCESS_ROLES: frozenset[str] = frozenset({"admin", "owner"})
USER_MANAGEMENT_ROLES: frozenset[str] = frozenset({"admin", "owner"})
PRIVILEGED_ROLE_MANAGERS: frozenset[str] = frozenset({"owner"})


def sanitize_user_security_snapshot(user: User | Any) -> dict[str, Any]:
    """Return a secret-free before/after state snapshot for persistent audit logs."""
    return sanitize_log_dict(
        {
            "role": str(getattr(user, "role", "")),
            "is_active": bool(getattr(user, "is_active", False)),
            "token_version": int(getattr(user, "token_version", 0)),
        }
    )


async def count_active_owners(session: AsyncSession) -> int:
    """Count active owner accounts, locking owner rows on PostgreSQL to prevent race conditions."""
    stmt = (
        select(User.id)
        .where(User.role == "owner", User.is_active.is_(True))
        .with_for_update()
    )
    rows = (await session.scalars(stmt)).all()
    return len(rows)


async def revoke_all_user_sessions(
    session: AsyncSession,
    user: User | Any,
    *,
    reason: str,
    now: datetime | None = None,
) -> None:
    """Increment token_version and revoke every active refresh session for a user."""
    current_time = now or datetime.now(timezone.utc)
    user.token_version = int(getattr(user, "token_version", 0)) + 1
    await session.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=current_time, revocation_reason=reason[:64])
    )


async def assert_can_delete_user(
    session: AsyncSession,
    *,
    actor: User | Any,
    target: User | Any,
) -> None:
    """Reject self-deletion, non-owner deletion of owners/privileged users, or deleting the last active owner."""
    if not getattr(actor, "is_active", False) or actor.role not in USER_MANAGEMENT_ROLES:
        raise APIError(403, "INSUFFICIENT_PRIVILEGES", "You are not permitted to delete user accounts.")
    if target.id == actor.id:
        raise APIError(409, "CANNOT_DELETE_SELF", "You cannot delete your own account.")
    if target.role == "owner":
        if actor.role != "owner":
            raise APIError(403, "OWNER_REQUIRED", "Only an active owner can modify an owner account.")
        if target.is_active and await count_active_owners(session) <= 1:
            raise APIError(
                409,
                "LAST_OWNER_PROTECTED",
                "The last active owner cannot be demoted, deactivated, or removed.",
            )
    elif target.role in PRIVILEGED_ROLES and actor.role != "owner":
        raise APIError(403, "OWNER_REQUIRED", "Only an active owner can remove privileged accounts.")


async def apply_user_security_change(
    session: AsyncSession,
    *,
    actor: User | Any,
    target: User | Any,
    updates: dict[str, Any],
    request_id: str | None = None,
    reason: str | None = None,
    now: datetime | None = None,
) -> tuple[bool, AdminAuditLog | None]:
    """Validate and apply role/activation updates, revoke sessions, and record an audit log entry."""
    if not getattr(actor, "is_active", False) or actor.role not in USER_MANAGEMENT_ROLES:
        raise APIError(403, "INSUFFICIENT_PRIVILEGES", "Role management requires administrator or owner access.")

    if "role" in updates and updates["role"] is None:
        raise APIError(422, "INVALID_ROLE", "Role cannot be null.")
    if "is_active" in updates and updates["is_active"] is None:
        raise APIError(422, "INVALID_ACTIVATION_STATE", "is_active cannot be null.")

    new_role = str(updates["role"]) if "role" in updates else str(target.role)
    new_active = bool(updates["is_active"]) if "is_active" in updates else bool(target.is_active)

    if new_role not in VALID_ROLES:
        raise APIError(422, "INVALID_ROLE", f"Unsupported role: {new_role}")

    role_changed = new_role != target.role
    active_changed = new_active != bool(target.is_active)

    # Reject any non-owner trying to touch an owner account even for no-op/deactivation checks.
    if target.role == "owner" and actor.role != "owner":
        raise APIError(403, "OWNER_REQUIRED", "Only an active owner can modify an owner account.")

    # Prevent any account from modifying its own role or deactivating itself.
    if target.id == actor.id:
        if new_active is False:
            raise APIError(409, "CANNOT_DEMOTE_SELF", "You cannot deactivate or demote your own account.")
        if role_changed:
            if (target.role == "owner" and new_role != "owner") or (
                target.role in ADMIN_ACCESS_ROLES and new_role not in ADMIN_ACCESS_ROLES
            ):
                raise APIError(409, "CANNOT_DEMOTE_SELF", "You cannot demote your own account.")
            raise APIError(403, "CANNOT_CHANGE_OWN_ROLE", "Users cannot change or elevate their own role.")

    # Only an active Owner may assign or revoke roles or alter privileged accounts.
    if role_changed and actor.role not in PRIVILEGED_ROLE_MANAGERS:
        raise APIError(403, "OWNER_REQUIRED", "Only an active owner can assign or revoke user roles.")
    if target.role in PRIVILEGED_ROLES and actor.role != "owner":
        raise APIError(403, "OWNER_REQUIRED", "Only an active owner can modify privileged accounts.")

    # Protect the last active Owner against demotion or deactivation.
    if target.role == "owner" and bool(target.is_active) and (new_role != "owner" or not new_active):
        if await count_active_owners(session) <= 1:
            raise APIError(
                409,
                "LAST_OWNER_PROTECTED",
                "The last active owner cannot be demoted, deactivated, or removed.",
            )

    if not role_changed and not active_changed:
        return False, None

    current_time = now or datetime.now(timezone.utc)
    before_state = sanitize_user_security_snapshot(target)

    target.role = new_role
    target.is_active = new_active
    await revoke_all_user_sessions(
        session,
        target,
        reason="privilege_or_status_changed",
        now=current_time,
    )

    after_state = sanitize_user_security_snapshot(target)

    if role_changed and active_changed:
        action = "user.security_updated"
    elif role_changed:
        action = "user.role_changed"
    elif not new_active:
        action = "user.deactivated"
    else:
        action = "user.reactivated"

    clean_req_id = sanitize_request_id(request_id) or get_current_request_id()
    clean_reason = redact_log_text(reason)[:500] if reason else None
    audit_entry = AdminAuditLog(
        id=uuid4(),
        actor_user_id=actor.id,
        actor_role=str(actor.role),
        target_user_id=target.id,
        action=action,
        request_id=clean_req_id,
        before_state=before_state,
        after_state=after_state,
        reason=clean_reason,
    )
    session.add(audit_entry)

    logger.info(
        "Admin user security state updated.",
        extra={
            "event": action,
            "request_id": clean_req_id,
            "context": {
                "actor_user_id": str(actor.id),
                "actor_role": str(actor.role),
                "target_user_id": str(target.id),
                "before_role": before_state["role"],
                "after_role": after_state["role"],
                "before_active": before_state["is_active"],
                "after_active": after_state["is_active"],
            },
        },
    )
    return True, audit_entry


async def bootstrap_owner_account(
    session: AsyncSession,
    *,
    user_id: UUID,
    reason: str,
    allow_additional: bool = False,
    now: datetime | None = None,
) -> tuple[User, AdminAuditLog | None]:
    """Explicitly promote an existing active admin UUID to owner with session rotation and audit logging."""
    user = await session.get(User, user_id)
    if user is None:
        raise APIError(404, "USER_NOT_FOUND", "Target account UUID does not exist.")
    if not user.is_active:
        raise APIError(409, "USER_INACTIVE", "Cannot bootstrap an inactive account as owner.")
    if user.role == "owner":
        return user, None
    if user.role != "admin":
        raise APIError(
            409,
            "ADMIN_ACCOUNT_REQUIRED",
            "Only an existing active admin account can be bootstrapped to owner.",
        )

    active_owners = await count_active_owners(session)
    if active_owners > 0 and not allow_additional:
        raise APIError(
            409,
            "OWNER_ALREADY_EXISTS",
            "An active owner already exists; use owner role management instead.",
        )

    current_time = now or datetime.now(timezone.utc)
    before_state = sanitize_user_security_snapshot(user)
    user.role = "owner"
    await revoke_all_user_sessions(
        session,
        user,
        reason="owner_bootstrapped",
        now=current_time,
    )
    after_state = sanitize_user_security_snapshot(user)

    audit_entry = AdminAuditLog(
        id=uuid4(),
        actor_user_id=user.id,
        actor_role="system_bootstrap",
        target_user_id=user.id,
        action="owner.bootstrapped",
        request_id="bootstrap_owner",
        before_state=before_state,
        after_state=after_state,
        reason=redact_log_text(reason)[:500] if reason else "Controlled initial owner bootstrap",
    )
    session.add(audit_entry)
    await session.commit()
    return user, audit_entry
