"""Password hashing and verification utilities (Argon2id)."""
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


# argon2-cffi is already a direct, pinned dependency. Keeping this adapter on
# that package avoids requiring an additional password-wrapper dependency.
password_hash = PasswordHasher()


def hash_password(password: str) -> str:
    """Return a secure Argon2id PHC hash for a plaintext password."""
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string.")
    return password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Check a plaintext password against an Argon2 hash."""
    if not plain_password or not hashed_password:
        return False
    try:
        return password_hash.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
        return False
