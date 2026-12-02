
"""Image validation utilities for AnimeWall."""

from collections.abc import Sequence
import hashlib
import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_FILE_SIZE = 15 * 1024 * 1024  # 15 MB
MIN_WIDTH = 300
MIN_HEIGHT = 300
MAX_WIDTH = 12000
MAX_HEIGHT = 12000
MAX_PIXELS = 40_000_000

ALLOWED_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

ALL_VARIANT_NAMES = ("original", "2k", "1080p", "mobile", "preview", "thumbnail")
_STRIPPED_INFO_KEYS = ("exif", "xmp", "icc_profile", "photoshop")


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails validation."""


@dataclass(frozen=True)
class ImageMetadata:
    width: int
    height: int
    content_type: str
    size_bytes: int
    checksum_sha256: str


def validate_image(
    file_bytes: bytes,
    content_type: str,
) -> ImageMetadata:
    """Validate image bytes and return verified metadata."""

    if not file_bytes:
        raise ImageValidationError("Image file is empty.")

    size_bytes = len(file_bytes)

    if size_bytes > MAX_FILE_SIZE:
        raise ImageValidationError("Image size exceeds the 15 MB limit.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(BytesIO(file_bytes)) as image:
                image_format = image.format
                width, height = image.size

                if image_format not in ALLOWED_FORMATS:
                    raise ImageValidationError(
                        "Only JPEG, PNG and WebP images are allowed."
                    )

                expected_content_type = ALLOWED_FORMATS[image_format]

                if content_type.lower() != expected_content_type:
                    raise ImageValidationError(
                        "Image content type does not match its actual format."
                    )

                if width < MIN_WIDTH or height < MIN_HEIGHT:
                    raise ImageValidationError(
                        "Image dimensions must be at least 300 x 300."
                    )

                if width > MAX_WIDTH or height > MAX_HEIGHT:
                    raise ImageValidationError(
                        "Image dimensions exceed the allowed limit."
                    )

                if width * height > MAX_PIXELS:
                    raise ImageValidationError(
                        "Image contains too many pixels."
                    )

                image.verify()

    except ImageValidationError:
        raise

    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
    ) as exc:
        raise ImageValidationError(
            "Uploaded file is not a valid image."
        ) from exc

    return ImageMetadata(
        width=width,
        height=height,
        content_type=expected_content_type,
        size_bytes=size_bytes,
        checksum_sha256=hashlib.sha256(file_bytes).hexdigest(),
    )


def _is_clean_sanitized_webp(image: Image.Image) -> bool:
    """Return True when input bytes are already single-frame sanitized WebP without metadata."""
    width, height = image.size
    return (
        image.format == "WEBP"
        and getattr(image, "n_frames", 1) == 1
        and MIN_WIDTH <= width <= MAX_WIDTH
        and MIN_HEIGHT <= height <= MAX_HEIGHT
        and (width * height) <= MAX_PIXELS
        and not any(key in image.info for key in _STRIPPED_INFO_KEYS)
    )


def _prepare_sanitized_source(file_bytes: bytes) -> tuple[Image.Image, bool]:
    """Load, verify single-frame constraint, EXIF-transpose, and normalize color mode."""
    with Image.open(BytesIO(file_bytes)) as opened:
        if getattr(opened, "n_frames", 1) > 1:
            raise ImageValidationError("Animated images are not supported.")
        clean_webp = _is_clean_sanitized_webp(opened)
        source = ImageOps.exif_transpose(opened)
        source.load()
        if source.mode not in ("RGB", "RGBA"):
            source = source.convert("RGBA" if "transparency" in source.info else "RGB")
        else:
            source = source.copy()
    return source, clean_webp


def _encode_webp_variant(
    source: Image.Image,
    max_size: tuple[int, int] | None,
    *,
    encoded_cache: dict[tuple[int, int, int], tuple[bytes, int, int, str]] | None = None,
) -> tuple[bytes, int, int, str]:
    """Encode a WebP variant, reusing identical resized dimensions at equal quality."""
    quality = 94 if max_size is None else 88
    image = source.copy()
    if max_size is not None:
        image.thumbnail(max_size, Image.Resampling.LANCZOS)
    width, height = image.size
    cache_key = (width, height, quality)
    if encoded_cache is not None and cache_key in encoded_cache:
        return encoded_cache[cache_key]

    output = BytesIO()
    image.save(output, format="WEBP", quality=quality, method=6)
    encoded = (output.getvalue(), width, height, "image/webp")
    if encoded_cache is not None:
        encoded_cache[cache_key] = encoded
    return encoded


def make_sanitized_original(file_bytes: bytes) -> tuple[bytes, int, int, str]:
    """Re-encode only the metadata-stripped original WebP for initial submission staging."""
    try:
        source, _ = _prepare_sanitized_source(file_bytes)
        return _encode_webp_variant(source, None)
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Uploaded image could not be safely re-encoded.") from exc


def make_sanitized_variants(
    file_bytes: bytes,
    *,
    variants: Sequence[str] | None = None,
    reuse_clean_webp_original: bool = False,
) -> dict[str, tuple[bytes, int, int, str]]:
    """Re-encode requested metadata-free WebP variants for promotion and preview generation.

    Identical resized target dimensions share encoded bytes to avoid duplicate lossy work,
    and ``reuse_clean_webp_original=True`` preserves already-sanitized WebP staging bytes
    without re-compressing ``original``.
    """
    requested = tuple(variants) if variants is not None else ALL_VARIANT_NAMES
    unknown = [name for name in requested if name not in ALL_VARIANT_NAMES]
    if unknown:
        raise ValueError(f"Unsupported variant name(s): {', '.join(unknown)}")

    try:
        source, clean_webp = _prepare_sanitized_source(file_bytes)
        mobile_bounds = (1920, 1080) if source.width >= source.height else (1080, 1920)
        bounds_map: dict[str, tuple[int, int] | None] = {
            "original": None,
            "2k": (2560, 2560),
            "1080p": (1920, 1920),
            "mobile": mobile_bounds,
            "preview": (1920, 1920),
            "thumbnail": (640, 640),
        }
        encoded_cache: dict[tuple[int, int, int], tuple[bytes, int, int, str]] = {}
        result: dict[str, tuple[bytes, int, int, str]] = {}
        for variant_name in requested:
            if variant_name == "original" and reuse_clean_webp_original and clean_webp:
                result["original"] = (file_bytes, source.width, source.height, "image/webp")
                continue
            result[variant_name] = _encode_webp_variant(
                source,
                bounds_map[variant_name],
                encoded_cache=encoded_cache,
            )
        return result
    except ImageValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Uploaded image could not be safely re-encoded.") from exc
