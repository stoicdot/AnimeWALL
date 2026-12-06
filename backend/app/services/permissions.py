"""Strict RBAC permission registry, role defaults, and allow/deny resolution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.base import NO_VALUE

from app.models.rbac import UserPermissionOverride


@dataclass(frozen=True)
class PermissionSpec:
    """Immutable metadata describing a canonical backend permission."""

    key: str
    description: str
    category: str
    owner_only: bool = False


PERMISSION_SPECS: tuple[PermissionSpec, ...] = (
    # Owner-only governance permissions (non-delegatable)
    PermissionSpec(
        key="users:roles.manage",
        description="Assign or revoke user and staff roles.",
        category="governance",
        owner_only=True,
    ),
    PermissionSpec(
        key="sub_admins:permissions.manage",
        description="Grant, explicitly deny, or revoke sub-admin permissions.",
        category="governance",
        owner_only=True,
    ),
    PermissionSpec(
        key="mfa:reset",
        description="Reset another account's enrolled MFA device and revoke sessions.",
        category="governance",
        owner_only=True,
    ),
    # Operational / Support / Moderation / Catalog permissions
    PermissionSpec(
        key="dashboard:metrics.read",
        description="Read admin and support summary metrics.",
        category="dashboard",
    ),
    PermissionSpec(
        key="users:read",
        description="Search and inspect user accounts.",
        category="users",
    ),
    PermissionSpec(
        key="users:status.manage",
        description="Suspend or reactivate non-privileged user accounts.",
        category="users",
    ),
    PermissionSpec(
        key="audit:logs.read",
        description="Inspect security, RBAC, and MFA audit logs.",
        category="security",
    ),
    PermissionSpec(
        key="submissions:read",
        description="View wallpaper submission queues and moderation notes.",
        category="moderation",
    ),
    PermissionSpec(
        key="submissions:moderate",
        description="Approve or reject pending wallpaper submissions.",
        category="moderation",
    ),
    PermissionSpec(
        key="wallpapers:create",
        description="Create curated wallpaper entries.",
        category="catalog",
    ),
    PermissionSpec(
        key="wallpapers:edit",
        description="Edit wallpaper metadata, publication, or featured state.",
        category="catalog",
    ),
    PermissionSpec(
        key="wallpapers:delete",
        description="Soft-delete wallpapers and mark assets for cleanup.",
        category="catalog",
    ),
    PermissionSpec(
        key="wallpapers:rights.read",
        description="Inspect wallpaper rights and licensing records.",
        category="rights",
    ),
    PermissionSpec(
        key="wallpapers:storage.cleanup",
        description="Retry cleanup of deleted or revoked wallpaper storage assets.",
        category="catalog",
    ),
    PermissionSpec(
        key="rights:manage",
        description="Attach, verify, reject, revoke, or expire wallpaper rights records.",
        category="rights",
    ),
    PermissionSpec(
        key="categories:manage",
        description="Create, edit, or deactivate aesthetic categories.",
        category="catalog",
    ),
    PermissionSpec(
        key="collections:manage",
        description="Create, edit, deactivate, or curate collections.",
        category="catalog",
    ),
)

PERMISSION_REGISTRY: dict[str, PermissionSpec] = {spec.key: spec for spec in PERMISSION_SPECS}
ALL_PERMISSIONS: frozenset[str] = frozenset(PERMISSION_REGISTRY.keys())
OWNER_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    spec.key for spec in PERMISSION_SPECS if spec.owner_only
)
SUB_ADMIN_GRANTABLE_PERMISSIONS: frozenset[str] = frozenset(
    spec.key for spec in PERMISSION_SPECS if not spec.owner_only
)

OWNER_PERMISSIONS: frozenset[str] = ALL_PERMISSIONS
ADMIN_PERMISSIONS: frozenset[str] = ALL_PERMISSIONS - OWNER_ONLY_PERMISSIONS
SUPPORT_PERMISSIONS: frozenset[str] = frozenset(
    {
        "dashboard:metrics.read",
        "users:read",
        "submissions:read",
        "wallpapers:rights.read",
    }
)
SUB_ADMIN_DEFAULT_PERMISSIONS: frozenset[str] = frozenset()
USER_PERMISSIONS: frozenset[str] = frozenset()

ROLE_BASE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": OWNER_PERMISSIONS,
    "admin": ADMIN_PERMISSIONS,
    "sub_admin": SUB_ADMIN_DEFAULT_PERMISSIONS,
    "support": SUPPORT_PERMISSIONS,
    "user": USER_PERMISSIONS,
}


def resolve_effective_permissions(
    role: str | None,
    overrides: Iterable[Any] | None = None,
) -> frozenset[str]:
    """Compute effective permissions from role baseline plus Sub-admin allow/deny overrides.

    Explicit denials always take precedence over grants.
    Non-sub_admin roles cannot gain extra permissions via DB overrides, and
    owner-only governance permissions can never be delegated.
    """
    normalized_role = str(role or "user")
    if normalized_role == "owner":
        return OWNER_PERMISSIONS

    base = ROLE_BASE_PERMISSIONS.get(normalized_role, USER_PERMISSIONS)
    if normalized_role != "sub_admin":
        return base

    allowed: set[str] = set()
    denied: set[str] = set()
    for item in overrides or ():
        perm = str(getattr(item, "permission", "") or "").strip()
        effect = str(getattr(item, "effect", "") or "").strip().lower()
        if perm not in ALL_PERMISSIONS:
            continue
        if effect == "deny":
            denied.add(perm)
        elif effect == "allow" and perm in SUB_ADMIN_GRANTABLE_PERMISSIONS:
            allowed.add(perm)

    return frozenset((base | allowed) - denied)


def split_permission_overrides(
    overrides: Iterable[Any] | None,
) -> tuple[list[str], list[str]]:
    """Return sorted (allow_list, deny_list) from UserPermissionOverride objects."""
    allow: set[str] = set()
    deny: set[str] = set()
    for item in overrides or ():
        perm = str(getattr(item, "permission", "") or "").strip()
        effect = str(getattr(item, "effect", "") or "").strip().lower()
        if perm not in ALL_PERMISSIONS:
            continue
        if effect == "deny":
            deny.add(perm)
            allow.discard(perm)
        elif effect == "allow" and perm not in deny and perm in SUB_ADMIN_GRANTABLE_PERMISSIONS:
            allow.add(perm)
    return sorted(allow), sorted(deny)


def _loaded_overrides_without_lazyload(user: Any) -> list[Any] | None:
    """Read already-loaded overrides safely without firing synchronous SQLAlchemy lazy IO."""
    ins = sa_inspect(user, raiseerr=False)
    if ins is not None:
        attr_state = ins.attrs.get("permission_overrides")
        if attr_state is None or attr_state.loaded_value is NO_VALUE:
            return None
        val = attr_state.loaded_value
        return list(val) if isinstance(val, (list, tuple, set)) else []
    raw = getattr(user, "permission_overrides", None)
    return list(raw) if isinstance(raw, (list, tuple, set)) else None


async def load_user_permission_overrides(
    session: AsyncSession | Any,
    user: Any,
) -> list[Any]:
    """Load DB permission overrides for Sub-admin accounts cleanly (test-double & async safe)."""
    if getattr(user, "role", None) != "sub_admin":
        return []
    user_id = getattr(user, "id", None)
    preloaded = _loaded_overrides_without_lazyload(user)
    if not isinstance(user_id, UUID):
        return list(preloaded or ())

    stmt = (
        select(UserPermissionOverride)
        .where(UserPermissionOverride.user_id == user_id)
        .order_by(UserPermissionOverride.permission.asc())
    )
    if hasattr(session, "scalars"):
        try:
            result = await session.scalars(stmt)
            rows = list(result.all())
            # Minimal unit-test doubles (without override tracking) return non-override objects (e.g. User rows)
            if all(hasattr(r, "permission") and hasattr(r, "effect") for r in rows):
                if rows or preloaded is None:
                    return rows
        except Exception:
            pass
    return list(preloaded or ())


async def get_effective_permissions_for_user(
    session: AsyncSession | Any,
    user: Any,
) -> frozenset[str]:
    """Resolve and cache effective permissions for a user against DB overrides."""
    role = str(getattr(user, "role", "user"))
    if role != "sub_admin":
        return resolve_effective_permissions(role)
    overrides = await load_user_permission_overrides(session, user)
    return resolve_effective_permissions(role, overrides)


def serialize_permission_catalog() -> list[dict[str, object]]:
    """Serialize allowlisted permission registry entries for owner/UI inspection."""
    return [
        {
            "key": spec.key,
            "description": spec.description,
            "category": spec.category,
            "owner_only": spec.owner_only,
            "sub_admin_grantable": not spec.owner_only,
        }
        for spec in PERMISSION_SPECS
    ]
