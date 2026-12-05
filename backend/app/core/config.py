"""Typed application settings loaded from environment variables."""
from functools import lru_cache
import ipaddress
import json
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_JWT_PLACEHOLDERS = (
    "replace_with",
    "unit-test-only",
    "changeme",
    "change_me",
    "your_secret",
    "example-secret",
    "secret-key-here",
)
_INSECURE_SUPABASE_PLACEHOLDERS = (
    "your_project",
    "your-project",
    "your_server_only_service_role_key",
    "replace_with",
    "changeme",
    "change_me",
)
_INSECURE_REDIS_PLACEHOLDERS = (
    "your_redis",
    "your-redis",
    "replace_with",
    "changeme",
    "change_me",
    "placeholder",
)
_DISALLOWED_PROD_CORS_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _normalize_postgres_asyncpg_url(value: str, *, field_name: str) -> str:
    """Normalize a PostgreSQL URL to postgresql+asyncpg:// without leaking secrets."""
    normalized = value.strip()
    if normalized.startswith("postgres://"):
        normalized = "postgresql+asyncpg://" + normalized.removeprefix("postgres://")
    elif normalized.startswith("postgresql://"):
        normalized = "postgresql+asyncpg://" + normalized.removeprefix("postgresql://")

    if not normalized.startswith("postgresql+asyncpg://"):
        raise ValueError(f"{field_name} must use PostgreSQL with the asyncpg driver.")
    return normalized


def _parse_string_list(value: Any, *, field_name: str) -> list[str]:
    """Parse JSON array strings, comma-separated strings, or iterables into stripped strings."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if not isinstance(parsed, list):
                raise ValueError(f"{field_name} JSON must be a list of strings.")
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [part.strip() for part in raw.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    raise ValueError(f"{field_name} must be a list or comma-separated string.")


class Settings(BaseSettings):
    """Application configuration; secrets are never stored in source code."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        validate_default=True,
    )
    # JWT authentication
    jwt_secret_key: SecretStr | None = None
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(
        default=15,
        ge=1,
        le=60,
    )
    jwt_refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        le=90,
    )
    mfa_encryption_key: SecretStr | None = None
    mfa_issuer_name: str = "AnimeWall"
    mfa_step_up_max_age_seconds: int = Field(default=600, ge=60, le=3600)
    mfa_challenge_expire_seconds: int = Field(default=300, ge=60, le=900)
    mfa_recovery_code_count: int = Field(default=10, ge=6, le=16)
    auth_access_cookie_name: str = "aw_access"
    auth_refresh_cookie_name: str = "aw_refresh"
    auth_csrf_cookie_name: str = "aw_csrf"
    cookie_secure: bool | None = None
    cookie_samesite_access: Literal["lax", "strict", "none"] = "lax"
    cookie_samesite_refresh: Literal["lax", "strict", "none"] = "strict"
    cookie_domain: str | None = None
    # Supabase Storage
    supabase_url: str | None = None
    supabase_service_role_key: SecretStr | None = None
    supabase_storage_bucket: str = "animewall"
    supabase_submission_bucket: str = "wallpaper-submissions"
    supabase_originals_bucket: str = "wallpaper-originals"
    supabase_previews_bucket: str = "wallpaper-previews"
    supabase_signed_url_expire_seconds: int = Field(default=60, ge=30, le=3600)

    app_name: str = "AnimeWall API"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api"

    # Required deliberately: developers must configure their own database URL.
    database_url: str = Field(min_length=1)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    sqlalchemy_echo: bool = False

    # Automated PostgreSQL backup and isolated restore verification
    backup_dir: str | None = None
    backup_retention_days: int = Field(default=14, ge=1, le=3650)
    backup_retention_min_count: int = Field(default=7, ge=1, le=365)
    database_restore_test_url: SecretStr | None = None
    backup_pg_bin_dir: str | None = None

    cors_origins: list[str] | str = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5500",
            "http://localhost:5500",
            "http://127.0.0.1:5501",
            "http://localhost:5501",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:8080",
            "http://localhost:8080",
        ]
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["auto", "json", "text"] = "auto"
    monitoring_webhook_url: SecretStr | None = None

    # Production API docs exposure and HTTPS/HSTS safeguards
    expose_docs_in_non_prod: bool = True
    https_enabled: bool = False
    hsts_max_age_seconds: int = Field(default=31536000, ge=0)
    hsts_include_subdomains: bool = True
    hsts_preload: bool = False

    # Rate limiting and trusted proxy IP detection
    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["auto", "memory", "redis"] = "auto"
    rate_limit_redis_url: SecretStr | None = None
    rate_limit_key_prefix: str = "animewall:rl"
    rate_limit_key_salt: SecretStr | None = None
    rate_limit_fail_closed: bool | None = None
    trusted_proxy_hosts: list[str] | str = Field(default_factory=list)

    rate_limit_login_ip_limit: int = Field(default=5, ge=1)
    rate_limit_login_ip_window_seconds: int = Field(default=300, ge=1)
    rate_limit_login_account_limit: int = Field(default=5, ge=1)
    rate_limit_login_account_window_seconds: int = Field(default=300, ge=1)

    rate_limit_register_ip_limit: int = Field(default=5, ge=1)
    rate_limit_register_ip_window_seconds: int = Field(default=3600, ge=1)

    rate_limit_refresh_ip_limit: int = Field(default=30, ge=1)
    rate_limit_refresh_ip_window_seconds: int = Field(default=300, ge=1)
    rate_limit_mfa_ip_limit: int = Field(default=10, ge=1)
    rate_limit_mfa_ip_window_seconds: int = Field(default=300, ge=1)
    rate_limit_mfa_user_limit: int = Field(default=5, ge=1)
    rate_limit_mfa_user_window_seconds: int = Field(default=300, ge=1)

    rate_limit_submission_user_limit: int = Field(default=5, ge=1)
    rate_limit_submission_user_window_seconds: int = Field(default=3600, ge=1)
    rate_limit_submission_ip_limit: int = Field(default=10, ge=1)
    rate_limit_submission_ip_window_seconds: int = Field(default=3600, ge=1)

    rate_limit_view_ip_limit: int = Field(default=60, ge=1)
    rate_limit_view_ip_window_seconds: int = Field(default=60, ge=1)

    rate_limit_download_limit: int = Field(default=20, ge=1)
    rate_limit_download_window_seconds: int = Field(default=60, ge=1)

    rate_limit_newsletter_ip_limit: int = Field(default=3, ge=1)
    rate_limit_newsletter_ip_window_seconds: int = Field(default=3600, ge=1)
    rate_limit_newsletter_email_limit: int = Field(default=1, ge=1)
    rate_limit_newsletter_email_window_seconds: int = Field(default=3600, ge=1)

    @property
    def is_production_like(self) -> bool:
        """Return True for production and staging deployments."""
        return self.app_env in {"production", "staging"}

    @property
    def effective_cookie_secure(self) -> bool:
        """Require Secure cookies in production/staging; default false on local HTTP dev."""
        if self.is_production_like:
            return True
        return bool(self.cookie_secure)

    @property
    def effective_log_format(self) -> Literal["json", "text"]:
        """Use JSON logs in production/staging and human-readable text in dev/test by default."""
        if self.log_format in {"json", "text"}:
            return self.log_format
        return "json" if self.is_production_like else "text"

    @property
    def expose_api_docs(self) -> bool:
        """Never expose Swagger, ReDoc, or OpenAPI schema in production."""
        if self.app_env == "production":
            return False
        return bool(self.expose_docs_in_non_prod)

    @property
    def effective_rate_limit_fail_closed(self) -> bool:
        """Production and staging always fail closed; dev/test default to local fallback."""
        if self.is_production_like:
            return True
        if self.rate_limit_fail_closed is not None:
            return self.rate_limit_fail_closed
        return False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def validate_cors_origins_syntax(cls, value: Any) -> list[str]:
        """Validate CORS origins syntax and disallow wildcards."""
        raw_items = _parse_string_list(value, field_name="CORS_ORIGINS")
        normalized: list[str] = []
        for origin in raw_items:
            if "*" in origin:
                raise ValueError("CORS_ORIGINS cannot contain wildcard '*' when credentials are enabled.")
            candidate = origin.rstrip("/")
            parsed = urlsplit(candidate)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
                raise ValueError(f"Invalid CORS origin URL: {origin!r}")
            normalized.append(candidate)
        return normalized

    @field_validator("trusted_proxy_hosts", mode="before")
    @classmethod
    def validate_trusted_proxy_hosts(cls, value: Any) -> list[str]:
        """Parse comma-separated or JSON proxy IPs/CIDRs and validate each entry."""
        items = _parse_string_list(value, field_name="TRUSTED_PROXY_HOSTS")
        validated: list[str] = []
        for entry in items:
            network = ipaddress.ip_network(entry, strict=False)
            validated.append(str(network))
        return validated

    @model_validator(mode="after")
    def validate_security_posture(self) -> "Settings":
        """Enforce mandatory security and rate-limiting invariants across environments."""
        if self.jwt_secret_key is not None:
            secret_value = self.jwt_secret_key.get_secret_value().strip()
            if len(secret_value) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")

        if self.mfa_encryption_key is not None:
            validate_mfa_encryption_key_format(self.mfa_encryption_key)

        if self.rate_limit_redis_url is not None:
            redis_raw = self.rate_limit_redis_url.get_secret_value().strip()
            if not redis_raw:
                raise ValueError("RATE_LIMIT_REDIS_URL cannot be blank when configured.")
            parsed_redis = urlsplit(redis_raw)
            if parsed_redis.scheme not in {"redis", "rediss"} or not parsed_redis.hostname:
                raise ValueError("RATE_LIMIT_REDIS_URL must be a valid redis:// or rediss:// URL.")

        if self.monitoring_webhook_url is not None:
            hook_raw = self.monitoring_webhook_url.get_secret_value().strip()
            if hook_raw:
                parsed_hook = urlsplit(hook_raw)
                if parsed_hook.scheme not in {"http", "https"} or not parsed_hook.hostname:
                    raise ValueError("MONITORING_WEBHOOK_URL must be a valid http:// or https:// URL.")

        if not self.is_production_like:
            return self

        if self.debug:
            raise ValueError("DEBUG must be false in production and staging.")

        validate_jwt_secret_for_env(self.jwt_secret_key, app_env=self.app_env)
        validate_mfa_encryption_key_for_env(self.mfa_encryption_key, app_env=self.app_env)
        validate_production_cors_origins(self.cors_origins, app_env=self.app_env)

        if not self.rate_limit_enabled:
            raise ValueError("RATE_LIMIT_ENABLED cannot be false in production or staging.")
        if self.rate_limit_backend == "memory":
            raise ValueError("RATE_LIMIT_BACKEND='memory' is forbidden in production or staging; use Redis.")
        if self.rate_limit_fail_closed is False:
            raise ValueError("RATE_LIMIT_FAIL_CLOSED cannot be disabled in production or staging.")
        validate_redis_url_for_env(self.rate_limit_redis_url, app_env=self.app_env)
        if self.https_enabled and self.hsts_max_age_seconds <= 0:
            raise ValueError("HSTS_MAX_AGE_SECONDS must be positive when HTTPS_ENABLED is true.")
        if self.cookie_secure is False:
            raise ValueError("COOKIE_SECURE cannot be false in production or staging.")

        validate_supabase_settings(
            self.supabase_url,
            self.supabase_service_role_key,
            app_env=self.app_env,
        )

        return self

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Require PostgreSQL and normalize standard URLs to asyncpg URLs."""
        return _normalize_postgres_asyncpg_url(value, field_name="DATABASE_URL")

    @field_validator("database_restore_test_url")
    @classmethod
    def validate_database_restore_test_url(cls, value: SecretStr | None) -> SecretStr | None:
        """Validate restore verification target PostgreSQL URL without exposing secrets."""
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        if not raw:
            return None
        normalized = _normalize_postgres_asyncpg_url(raw, field_name="DATABASE_RESTORE_TEST_URL")
        return SecretStr(normalized)

    @field_validator("api_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/"):
            value = f"/{value}"
        return value.rstrip("/") or "/api"


def validate_jwt_secret_for_env(secret: SecretStr | None, *, app_env: str) -> None:
    """Validate JWT_SECRET_KEY presence, minimum length, and production non-placeholder strength."""
    if secret is None or not secret.get_secret_value().strip():
        raise ValueError("JWT_SECRET_KEY must be configured at application startup.")
    raw = secret.get_secret_value().strip()
    if len(raw) < 32:
        raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")
    if app_env in {"production", "staging"}:
        lowered = raw.lower()
        if any(marker in lowered for marker in _INSECURE_JWT_PLACEHOLDERS):
            raise ValueError("JWT_SECRET_KEY cannot use a placeholder or test value in production/staging.")
        if len(set(raw)) < 8:
            raise ValueError("JWT_SECRET_KEY does not have sufficient character diversity for production.")


def validate_mfa_encryption_key_format(secret: SecretStr) -> None:
    """Validate that an explicit MFA_ENCRYPTION_KEY is a valid URL-safe base64 Fernet key."""
    from cryptography.fernet import Fernet

    raw = secret.get_secret_value().strip()
    if not raw:
        raise ValueError("MFA_ENCRYPTION_KEY cannot be blank when configured.")
    try:
        Fernet(raw.encode("ascii"))
    except Exception as exc:
        raise ValueError("MFA_ENCRYPTION_KEY must be a valid 32-byte URL-safe base64 Fernet key.") from exc


def validate_mfa_encryption_key_for_env(secret: SecretStr | None, *, app_env: str) -> None:
    """Require a dedicated non-placeholder MFA_ENCRYPTION_KEY in production and staging."""
    if app_env not in {"production", "staging"}:
        if secret is not None:
            validate_mfa_encryption_key_format(secret)
        return
    if secret is None or not secret.get_secret_value().strip():
        raise ValueError("MFA_ENCRYPTION_KEY is mandatory in production and staging.")
    raw = secret.get_secret_value().strip()
    lowered = raw.lower()
    if any(marker in lowered for marker in _INSECURE_JWT_PLACEHOLDERS):
        raise ValueError("MFA_ENCRYPTION_KEY cannot use a placeholder value in production/staging.")
    validate_mfa_encryption_key_format(secret)


def validate_production_cors_origins(origins: list[str], *, app_env: str) -> None:
    """Validate CORS origins for production and staging deployments."""
    if not origins:
        raise ValueError("CORS_ORIGINS must specify at least one explicit origin in production/staging.")
    for origin in origins:
        if "*" in origin:
            raise ValueError("CORS_ORIGINS cannot contain wildcards in production/staging.")
        parsed = urlsplit(origin)
        host = (parsed.hostname or "").lower()
        if app_env == "production" and parsed.scheme != "https":
            raise ValueError("Production CORS_ORIGINS must use https:// origins only.")
        if host in _DISALLOWED_PROD_CORS_HOSTS:
            raise ValueError("CORS_ORIGINS cannot include localhost or loopback hosts in production/staging.")


def validate_supabase_settings(
    supabase_url: str | None,
    service_role_key: SecretStr | None,
    *,
    app_env: str,
) -> None:
    """Validate SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY without exposing secret values."""
    if supabase_url is not None and supabase_url.strip():
        parsed = urlsplit(supabase_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("SUPABASE_URL must be a valid HTTP(S) URL.")

    if app_env not in {"production", "staging"}:
        return

    if supabase_url is None or not supabase_url.strip():
        raise ValueError("SUPABASE_URL is required in production and staging.")
    cleaned_url = supabase_url.strip()
    parsed = urlsplit(cleaned_url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("SUPABASE_URL must use https:// in production and staging.")
    lowered_url = cleaned_url.lower()
    if any(marker in lowered_url for marker in _INSECURE_SUPABASE_PLACEHOLDERS):
        raise ValueError("SUPABASE_URL cannot use a placeholder value in production or staging.")

    if service_role_key is None or not service_role_key.get_secret_value().strip():
        raise ValueError("SUPABASE_SERVICE_ROLE_KEY is required in production and staging.")
    raw_key = service_role_key.get_secret_value().strip()
    if len(raw_key) < 20 or any(marker in raw_key.lower() for marker in _INSECURE_SUPABASE_PLACEHOLDERS):
        raise ValueError("SUPABASE_SERVICE_ROLE_KEY cannot use a placeholder or empty value in production or staging.")


def validate_redis_url_for_env(redis_url: SecretStr | None, *, app_env: str) -> None:
    """Require a non-placeholder redis:// or rediss:// URL in production and staging."""
    if app_env not in {"production", "staging"}:
        return
    if redis_url is None or not redis_url.get_secret_value().strip():
        raise ValueError("RATE_LIMIT_REDIS_URL is mandatory in production and staging.")
    raw = redis_url.get_secret_value().strip()
    lowered = raw.lower()
    if any(marker in lowered for marker in _INSECURE_REDIS_PLACEHOLDERS):
        raise ValueError("RATE_LIMIT_REDIS_URL cannot use a placeholder value in production or staging.")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
        raise ValueError("RATE_LIMIT_REDIS_URL must be a valid redis:// or rediss:// URL.")


def validate_startup_security(app_settings: Settings) -> None:
    """Run startup security checks before serving HTTP traffic."""
    app_settings.validate_security_posture()
    validate_jwt_secret_for_env(app_settings.jwt_secret_key, app_env=app_settings.app_env)
    validate_mfa_encryption_key_for_env(app_settings.mfa_encryption_key, app_env=app_settings.app_env)
    validate_redis_url_for_env(app_settings.rate_limit_redis_url, app_env=app_settings.app_env)


def get_uvicorn_proxy_kwargs(app_settings: Settings) -> dict[str, Any]:
    """Build Uvicorn proxy-header flags aligned strictly with TRUSTED_PROXY_HOSTS."""
    if not app_settings.trusted_proxy_hosts:
        return {"proxy_headers": False}
    return {
        "proxy_headers": True,
        "forwarded_allow_ips": ",".join(app_settings.trusted_proxy_hosts),
    }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one cached settings instance for the process."""
    return Settings()


settings = get_settings()
