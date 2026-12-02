"""Supabase Storage operations with lazy SDK loading."""
import asyncio
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urljoin

from app.core.config import settings
from app.core.monitoring import capture_operational_error

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


class StorageError(Exception):
    """Raised when a storage operation fails."""


@lru_cache(maxsize=1)
def get_storage_client() -> Any:
    """Create and cache the Supabase client only when storage is used."""
    if not settings.supabase_url:
        raise StorageError("Supabase URL is not configured.")
    if not settings.supabase_service_role_key:
        raise StorageError("Supabase secret key is not configured.")
    try:
        from supabase import create_client  # imported lazily for local/test use

        return create_client(
            settings.supabase_url,
            settings.supabase_service_role_key.get_secret_value(),
        )
    except StorageError:
        raise
    except Exception as exc:
        capture_operational_error(
            "storage.supabase_failed",
            "Could not initialize Supabase Storage client.",
            severity="error",
            exc=exc,
            context={"operation": "init_client"},
        )
        raise StorageError("Could not initialize Supabase Storage client.") from None


def _validate_object_path(object_path: str) -> None:
    """Reject absolute paths, traversal and empty path segments."""
    path = PurePosixPath(object_path)
    if (
        not object_path
        or path.is_absolute()
        or "\\" in object_path
        or any(part in ("", ".", "..") for part in object_path.split("/"))
    ):
        raise StorageError("Invalid storage object path.")


def _normalise_url(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("signedURL", "signedUrl", "publicUrl", "publicURL", "url"):
            if value.get(key):
                return str(value[key])
        data = value.get("data")
        if isinstance(data, dict):
            return _normalise_url(data)
    return None


def get_public_image_url(*, bucket: str, object_path: str) -> str | None:
    """Return a public URL, or None when storage is not configured."""
    _validate_object_path(object_path)
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return None
    try:
        value = get_storage_client().storage.from_(bucket).get_public_url(object_path)
        url = _normalise_url(value)
        if url and url.startswith("/") and settings.supabase_url:
            return urljoin(settings.supabase_url.rstrip("/") + "/", url.lstrip("/"))
        return url
    except Exception:
        return None


async def create_signed_image_url(*, bucket: str, object_path: str, expires_in: int | None = None) -> str:
    """Create a short-lived signed URL for a private image asset."""
    _validate_object_path(object_path)
    duration = expires_in or settings.supabase_signed_url_expire_seconds

    def _sign() -> str:
        client = get_storage_client()
        result = client.storage.from_(bucket).create_signed_url(
            object_path,
            duration,
            {"download": True}
)
        url = _normalise_url(result)
        if not url:
            raise StorageError("Storage did not return a signed URL.")
        if url.startswith("/") and settings.supabase_url:
            url = urljoin(settings.supabase_url.rstrip("/") + "/", url.lstrip("/"))
        return url

    try:
        return await asyncio.to_thread(_sign)
    except StorageError:
        raise
    except Exception as exc:
        capture_operational_error(
            "storage.supabase_failed",
            "Could not create signed image URL.",
            severity="error",
            exc=exc,
            context={"operation": "create_signed_url", "bucket": bucket},
        )
        raise StorageError("Could not create a signed image URL.") from None


async def download_image_bytes(*, bucket: str, object_path: str) -> bytes:
    """Download an object from a private storage bucket."""
    _validate_object_path(object_path)

    def _download() -> bytes:
        result = get_storage_client().storage.from_(bucket).download(object_path)
        if not isinstance(result, bytes) or not result:
            raise StorageError("Storage returned an empty image.")
        return result

    try:
        return await asyncio.to_thread(_download)
    except StorageError:
        raise
    except Exception as exc:
        capture_operational_error(
            "storage.supabase_failed",
            "Image download from Supabase Storage failed.",
            severity="error",
            exc=exc,
            context={"operation": "download", "bucket": bucket},
        )
        raise StorageError("Image download from storage failed.") from None


async def upload_image(
    *,
    file_bytes: bytes,
    object_path: str,
    content_type: str,
    bucket: str | None = None,
    cache_control: str | None = None,
) -> str:
    """Upload validated image bytes and return the storage object path."""
    _validate_object_path(object_path)
    if not file_bytes:
        raise StorageError("Cannot upload an empty file.")
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise StorageError("Unsupported image content type.")

    file_options = {"content-type": content_type, "upsert": "false"}
    if cache_control is not None:
        file_options["cache-control"] = str(cache_control)

    def _upload() -> None:
        client = get_storage_client()
        client.storage.from_(bucket or settings.supabase_storage_bucket).upload(
            path=object_path,
            file=file_bytes,
            file_options=file_options,
        )

    try:
        await asyncio.to_thread(_upload)
        return object_path
    except StorageError:
        raise
    except Exception as exc:
        capture_operational_error(
            "storage.supabase_failed",
            "Image upload to Supabase Storage failed.",
            severity="error",
            exc=exc,
            context={"operation": "upload", "bucket": bucket or settings.supabase_storage_bucket},
        )
        raise StorageError("Image upload failed.") from None


async def delete_image(*, object_path: str, bucket: str | None = None) -> None:
    """Delete an image from Supabase Storage."""
    _validate_object_path(object_path)

    def _delete() -> None:
        client = get_storage_client()
        client.storage.from_(bucket or settings.supabase_storage_bucket).remove([object_path])

    try:
        await asyncio.to_thread(_delete)
    except StorageError:
        raise
    except Exception as exc:
        capture_operational_error(
            "storage.supabase_failed",
            "Image deletion from Supabase Storage failed.",
            severity="error",
            exc=exc,
            context={"operation": "delete", "bucket": bucket or settings.supabase_storage_bucket},
        )
        raise StorageError("Image deletion failed.") from None
