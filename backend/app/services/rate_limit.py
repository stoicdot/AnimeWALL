"""Configurable rate limiting with Redis multi-worker support and trusted-proxy IP detection."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import logging
import math
import time
from typing import Protocol
from uuid import UUID

from fastapi import Request
from redis import asyncio as redis_asyncio
from redis.exceptions import RedisError

from app.core.config import Settings, settings
from app.core.exceptions import APIError
from app.core.monitoring import capture_operational_error

logger = logging.getLogger(__name__)

_DEV_FALLBACK_KEY_SALT = "animewall-dev-rate-limit-key-salt"

_FIXED_WINDOW_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("PEXPIRE", KEYS[1], ARGV[1])
end
local pttl = redis.call("PTTL", KEYS[1])
if pttl < 0 then
    redis.call("PEXPIRE", KEYS[1], ARGV[1])
    pttl = tonumber(ARGV[1])
end
return {current, pttl}
"""

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True, slots=True)
class RateLimitRule:
    """Single fixed-window rate-limit check for an identity key."""

    scope: str
    key_kind: str
    identifier: str
    limit: int
    window_seconds: int


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of consuming one unit from a rate-limit bucket."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    reset_at: int
    scope: str
    key_kind: str


class RateLimitBackend(Protocol):
    """Abstract storage backend for rate-limit counters."""

    async def consume(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str,
        key_kind: str,
    ) -> RateLimitDecision:
        """Increment and evaluate a rate-limit key."""


@dataclass(slots=True)
class _WindowEntry:
    count: int
    expires_at: float


class InMemoryRateLimitBackend:
    """Process-local fixed-window rate limiter protected by an asyncio lock."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        wall_clock: Callable[[], float] | None = None,
    ) -> None:
        self._lock = asyncio.Lock()
        self._entries: dict[str, _WindowEntry] = {}
        self._clock = clock or time.monotonic
        self._wall_clock = wall_clock or time.time

    async def consume(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str,
        key_kind: str,
    ) -> RateLimitDecision:
        async with self._lock:
            now = self._clock()
            if len(self._entries) > 4096:
                expired = [item_key for item_key, item in self._entries.items() if item.expires_at <= now]
                for item_key in expired:
                    self._entries.pop(item_key, None)

            entry = self._entries.get(key)
            if entry is None or entry.expires_at <= now:
                expires_at = now + window_seconds
                count = 1
            else:
                expires_at = entry.expires_at
                count = entry.count + 1

            self._entries[key] = _WindowEntry(count=count, expires_at=expires_at)
            remaining_seconds = max(0.0, expires_at - now)
            retry_after = max(1, math.ceil(remaining_seconds))
            reset_at = int(math.ceil(self._wall_clock() + remaining_seconds))
            return RateLimitDecision(
                allowed=count <= limit,
                limit=limit,
                remaining=max(0, limit - count),
                retry_after=retry_after,
                reset_at=reset_at,
                scope=scope,
                key_kind=key_kind,
            )

    def reset(self) -> None:
        """Clear all stored in-memory counters."""
        self._entries.clear()


class RedisRateLimitBackend:
    """Atomic Lua-backed Redis rate limiter shared across application workers."""

    def __init__(
        self,
        redis_url: str | None = None,
        *,
        client: redis_asyncio.Redis | None = None,
        wall_clock: Callable[[], float] | None = None,
    ) -> None:
        if client is None and not redis_url:
            raise ValueError("Either redis_url or an existing Redis client is required.")
        self._owns_client = client is None
        self._client = client or redis_asyncio.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=False,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
            health_check_interval=30,
        )
        self._wall_clock = wall_clock or time.time

    async def consume(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        scope: str,
        key_kind: str,
    ) -> RateLimitDecision:
        window_ms = max(1, int(window_seconds) * 1000)
        raw_result = await self._client.eval(_FIXED_WINDOW_LUA, 1, key, window_ms)
        if not isinstance(raw_result, (list, tuple)) or len(raw_result) != 2:
            raise RuntimeError("Unexpected Redis rate-limit script response.")
        count = int(raw_result[0])
        pttl_ms = max(1, int(raw_result[1]))
        retry_after = max(1, math.ceil(pttl_ms / 1000))
        reset_at = int(math.ceil(self._wall_clock() + (pttl_ms / 1000)))
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after=retry_after,
            reset_at=reset_at,
            scope=scope,
            key_kind=key_kind,
        )

    async def ping(self) -> bool:
        """Verify Redis reachability for readiness checks."""
        return bool(await self._client.ping())

    async def dispose(self) -> None:
        """Close owned Redis connections during shutdown."""
        if self._owns_client:
            await self._client.aclose()


def _parse_ip(raw_value: str) -> IPAddress | None:
    candidate = raw_value.strip().strip('"').strip("'")
    if not candidate:
        return None
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        candidate = candidate.split(":", 1)[0]
    if "%" in candidate:
        candidate = candidate.split("%", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def parse_trusted_proxy_networks(entries: Sequence[str]) -> tuple[IPNetwork, ...]:
    """Compile configured trusted proxy IPs and CIDRs into network objects."""
    networks: list[IPNetwork] = []
    for entry in entries:
        raw = str(entry).strip()
        if not raw:
            continue
        networks.append(ipaddress.ip_network(raw, strict=False))
    return tuple(networks)


def _is_trusted_proxy(ip_obj: IPAddress, trusted_networks: Sequence[IPNetwork]) -> bool:
    return any(ip_obj in network for network in trusted_networks)


def resolve_client_ip(
    request: Request,
    trusted_proxy_hosts: Sequence[str] | None = None,
) -> str:
    """Resolve the client IP, honoring X-Forwarded-For only from configured trusted proxies."""
    peer_raw = request.client.host if request.client and request.client.host else ""
    peer_ip = _parse_ip(peer_raw)
    proxies = trusted_proxy_hosts if trusted_proxy_hosts is not None else settings.trusted_proxy_hosts
    trusted_networks = parse_trusted_proxy_networks(proxies)

    if peer_ip is None:
        return peer_raw.strip() or "unknown"

    if not trusted_networks or not _is_trusted_proxy(peer_ip, trusted_networks):
        return str(peer_ip)

    forwarded_headers = request.headers.getlist("x-forwarded-for")
    if not forwarded_headers:
        return str(peer_ip)

    hops: list[str] = []
    for header_value in forwarded_headers:
        for item in header_value.split(","):
            stripped = item.strip()
            if stripped:
                hops.append(stripped)

    for raw_hop in reversed(hops):
        hop_ip = _parse_ip(raw_hop)
        if hop_ip is None:
            break
        if _is_trusted_proxy(hop_ip, trusted_networks):
            continue
        return str(hop_ip)

    return str(peer_ip)


def normalize_email_for_rate_limit(email: str) -> str:
    """Normalize an email address consistently before hashing."""
    return email.strip().lower()


def _resolve_key_salt(app_settings: Settings) -> bytes:
    if app_settings.rate_limit_key_salt is not None:
        return app_settings.rate_limit_key_salt.get_secret_value().encode("utf-8")
    if app_settings.jwt_secret_key is not None:
        return app_settings.jwt_secret_key.get_secret_value().encode("utf-8")
    return _DEV_FALLBACK_KEY_SALT.encode("utf-8")


def hash_rate_limit_identity(
    scope: str,
    key_kind: str,
    raw_value: str,
    *,
    app_settings: Settings | None = None,
) -> str:
    """Compute a domain-separated HMAC-SHA256 digest so raw IPs/emails never appear in keys."""
    active_settings = app_settings or settings
    salt = _resolve_key_salt(active_settings)
    payload = f"{scope}:{key_kind}:{raw_value}".encode("utf-8")
    return hmac.new(salt, payload, hashlib.sha256).hexdigest()


class RateLimiter:
    """Coordinates backend selection, key hashing, fail-closed policy, and HTTP 429 responses."""

    def __init__(
        self,
        *,
        app_settings: Settings | None = None,
        memory_backend: InMemoryRateLimitBackend | None = None,
        redis_backend: RedisRateLimitBackend | None = None,
    ) -> None:
        self._settings = app_settings or settings
        self._memory_backend = memory_backend or InMemoryRateLimitBackend()
        self._redis_backend = redis_backend

    def _get_redis_backend(self) -> RedisRateLimitBackend | None:
        if self._redis_backend is not None:
            return self._redis_backend
        if self._settings.rate_limit_redis_url is None:
            return None
        self._redis_backend = RedisRateLimitBackend(
            self._settings.rate_limit_redis_url.get_secret_value()
        )
        return self._redis_backend

    def _build_storage_key(self, rule: RateLimitRule) -> str:
        digest = hash_rate_limit_identity(
            rule.scope,
            rule.key_kind,
            rule.identifier,
            app_settings=self._settings,
        )
        prefix = self._settings.rate_limit_key_prefix.strip(":") or "animewall:rl"
        return f"{prefix}:{rule.scope}:{rule.key_kind}:{digest}"

    async def _consume_rule(self, rule: RateLimitRule) -> RateLimitDecision:
        key = self._build_storage_key(rule)
        mode = self._settings.rate_limit_backend
        fail_closed = self._settings.effective_rate_limit_fail_closed

        if mode == "memory":
            if fail_closed:
                capture_operational_error(
                    "rate_limit.redis_failed",
                    f"In-memory rate limiting is forbidden in {self._settings.app_env}.",
                    severity="error",
                )
                raise APIError(
                    503,
                    "RATE_LIMIT_STORAGE_UNAVAILABLE",
                    "Rate limiting storage is not configured for this environment.",
                )
            return await self._memory_backend.consume(
                key,
                limit=rule.limit,
                window_seconds=rule.window_seconds,
                scope=rule.scope,
                key_kind=rule.key_kind,
            )

        redis_backend = self._get_redis_backend()
        if redis_backend is None:
            if mode == "redis" or (self._settings.app_env in {"production", "staging"} and fail_closed):
                capture_operational_error(
                    "rate_limit.redis_failed",
                    "RATE_LIMIT_REDIS_URL is required when Redis rate limiting is enabled.",
                    severity="error",
                )
                raise APIError(
                    503,
                    "RATE_LIMIT_STORAGE_UNAVAILABLE",
                    "Rate limiting service is temporarily unavailable.",
                )
            return await self._memory_backend.consume(
                key,
                limit=rule.limit,
                window_seconds=rule.window_seconds,
                scope=rule.scope,
                key_kind=rule.key_kind,
            )

        try:
            return await redis_backend.consume(
                key,
                limit=rule.limit,
                window_seconds=rule.window_seconds,
                scope=rule.scope,
                key_kind=rule.key_kind,
            )
        except (RedisError, OSError, TimeoutError, RuntimeError) as exc:
            capture_operational_error(
                "rate_limit.redis_failed",
                "Rate-limit Redis backend failure.",
                severity="error" if fail_closed else "warning",
                exc=exc,
                context={"fail_closed": fail_closed, "scope": rule.scope},
            )
            if fail_closed:
                raise APIError(
                    503,
                    "RATE_LIMIT_STORAGE_UNAVAILABLE",
                    "Rate limiting service is temporarily unavailable.",
                ) from None
            logger.warning("Falling back to local in-memory rate limiter in %s.", self._settings.app_env)
            return await self._memory_backend.consume(
                key,
                limit=rule.limit,
                window_seconds=rule.window_seconds,
                scope=rule.scope,
                key_kind=rule.key_kind,
            )

    async def enforce(self, rules: Sequence[RateLimitRule]) -> list[RateLimitDecision]:
        """Evaluate rules sequentially and raise HTTP 429 with Retry-After when exceeded."""
        if not self._settings.rate_limit_enabled or not rules:
            return []

        decisions: list[RateLimitDecision] = []
        for rule in rules:
            decision = await self._consume_rule(rule)
            decisions.append(decision)
            if not decision.allowed:
                raise APIError(
                    429,
                    "RATE_LIMIT_EXCEEDED",
                    "Too many requests. Please try again later.",
                    headers={
                        "Retry-After": str(decision.retry_after),
                        "X-RateLimit-Limit": str(decision.limit),
                        "X-RateLimit-Remaining": "0",
                        "X-RateLimit-Reset": str(decision.reset_at),
                    },
                )
        return decisions

    def reset_memory(self) -> None:
        """Clear process-local counters (primarily for test isolation)."""
        self._memory_backend.reset()

    async def check_readiness(self, *, request_id: str | None = None) -> str:
        """Return active rate-limit backend readiness state without leaking URLs."""
        if not self._settings.rate_limit_enabled:
            return "disabled"
        mode = self._settings.rate_limit_backend
        if mode == "memory" or (mode == "auto" and self._settings.rate_limit_redis_url is None and self._redis_backend is None):
            return "memory"
        redis_backend = self._get_redis_backend()
        if redis_backend is None:
            capture_operational_error(
                "rate_limit.redis_failed",
                "Redis rate limiter is enabled without a Redis URL.",
                severity="error",
                request_id=request_id,
            )
            return "unavailable"
        try:
            ok = await redis_backend.ping()
            return "connected" if ok else "unavailable"
        except (RedisError, OSError, TimeoutError, RuntimeError) as exc:
            capture_operational_error(
                "rate_limit.redis_failed",
                "Redis readiness ping failed.",
                severity="error",
                exc=exc,
                request_id=request_id,
            )
            return "unavailable"

    async def dispose(self) -> None:
        """Close owned backend resources."""
        if self._redis_backend is not None:
            await self._redis_backend.dispose()
            self._redis_backend = None


_rate_limiter = RateLimiter(app_settings=settings)


def get_rate_limiter() -> RateLimiter:
    """Return the active process-level RateLimiter instance."""
    return _rate_limiter


def set_rate_limiter(limiter: RateLimiter) -> None:
    """Replace the active RateLimiter (intended for automated tests)."""
    global _rate_limiter
    _rate_limiter = limiter


def reset_rate_limiter_state() -> None:
    """Reset process-local rate limit counters and rebuild defaults from current settings."""
    _rate_limiter.reset_memory()


async def dispose_rate_limiter() -> None:
    """Release rate-limiter network resources on app shutdown."""
    await _rate_limiter.dispose()


async def enforce_login_rate_limit(request: Request, email: str) -> None:
    """Apply per-IP and per-account hashed rate limits to login attempts."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    normalized_email = normalize_email_for_rate_limit(email)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="auth_login",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_login_ip_limit,
                window_seconds=limiter._settings.rate_limit_login_ip_window_seconds,
            ),
            RateLimitRule(
                scope="auth_login",
                key_kind="account",
                identifier=normalized_email,
                limit=limiter._settings.rate_limit_login_account_limit,
                window_seconds=limiter._settings.rate_limit_login_account_window_seconds,
            ),
        )
    )


async def enforce_register_rate_limit(request: Request) -> None:
    """Apply per-IP rate limiting to account registration."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="auth_register",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_register_ip_limit,
                window_seconds=limiter._settings.rate_limit_register_ip_window_seconds,
            ),
        )
    )


async def enforce_refresh_rate_limit(request: Request) -> None:
    """Apply per-IP rate limiting to refresh-token rotation attempts."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="auth_refresh",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_refresh_ip_limit,
                window_seconds=limiter._settings.rate_limit_refresh_ip_window_seconds,
            ),
        )
    )


async def enforce_mfa_rate_limit(request: Request, user_id: UUID | None) -> None:
    """Apply per-IP and per-user rate limits to MFA verification, enrollment, and recovery attempts."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    rules: list[RateLimitRule] = [
        RateLimitRule(
            scope="auth_mfa",
            key_kind="ip",
            identifier=client_ip,
            limit=limiter._settings.rate_limit_mfa_ip_limit,
            window_seconds=limiter._settings.rate_limit_mfa_ip_window_seconds,
        )
    ]
    if user_id is not None:
        rules.append(
            RateLimitRule(
                scope="auth_mfa",
                key_kind="user",
                identifier=str(user_id),
                limit=limiter._settings.rate_limit_mfa_user_limit,
                window_seconds=limiter._settings.rate_limit_mfa_user_window_seconds,
            )
        )
    await limiter.enforce(tuple(rules))


async def enforce_submission_rate_limit(request: Request, user_id: UUID) -> None:
    """Apply per-user and aggregate per-IP limits to wallpaper submissions."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="submissions_create",
                key_kind="user",
                identifier=str(user_id),
                limit=limiter._settings.rate_limit_submission_user_limit,
                window_seconds=limiter._settings.rate_limit_submission_user_window_seconds,
            ),
            RateLimitRule(
                scope="submissions_create",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_submission_ip_limit,
                window_seconds=limiter._settings.rate_limit_submission_ip_window_seconds,
            ),
        )
    )


async def enforce_view_rate_limit(request: Request) -> None:
    """Apply per-IP rate limiting to wallpaper view tracking."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="wallpaper_views",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_view_ip_limit,
                window_seconds=limiter._settings.rate_limit_view_ip_window_seconds,
            ),
        )
    )


async def enforce_download_rate_limit(request: Request, user_id: UUID | None) -> None:
    """Apply per-user (or IP fallback when anonymous) rate limiting to signed downloads."""
    limiter = get_rate_limiter()
    if user_id is not None:
        key_kind = "user"
        identifier = str(user_id)
    else:
        key_kind = "ip"
        identifier = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="wallpaper_downloads",
                key_kind=key_kind,
                identifier=identifier,
                limit=limiter._settings.rate_limit_download_limit,
                window_seconds=limiter._settings.rate_limit_download_window_seconds,
            ),
        )
    )


async def enforce_newsletter_rate_limit(request: Request, email: str) -> None:
    """Apply per-IP and per-email hashed rate limits to newsletter requests."""
    limiter = get_rate_limiter()
    client_ip = resolve_client_ip(request, limiter._settings.trusted_proxy_hosts)
    normalized_email = normalize_email_for_rate_limit(email)
    await limiter.enforce(
        (
            RateLimitRule(
                scope="newsletter_subscribe",
                key_kind="ip",
                identifier=client_ip,
                limit=limiter._settings.rate_limit_newsletter_ip_limit,
                window_seconds=limiter._settings.rate_limit_newsletter_ip_window_seconds,
            ),
            RateLimitRule(
                scope="newsletter_subscribe",
                key_kind="email",
                identifier=normalized_email,
                limit=limiter._settings.rate_limit_newsletter_email_limit,
                window_seconds=limiter._settings.rate_limit_newsletter_email_window_seconds,
            ),
        )
    )
