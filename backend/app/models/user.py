
"""User database model."""
from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    Text,
    Uuid,
    text,
)
from app.models.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    """Registered AnimeWall user."""

    __tablename__ = "users"

    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'support', 'sub_admin', 'admin', 'owner')",
            name="valid_role",
        ),
        CheckConstraint(
            "token_version >= 0",
            name="valid_token_version",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    username: Mapped[str] = mapped_column(
        String(32),
        unique=True,
        nullable=False,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(16),
        default="user",
        server_default=text("'user'"),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    token_version: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    mfa_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    mfa_enrolled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    mfa_secret_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    mfa_pending_secret_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    mfa_last_verified_timestep: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    wallpapers: Mapped[list["Wallpaper"]] = relationship(
        back_populates="creator", foreign_keys="Wallpaper.created_by"
    )
    submitted_rights_records: Mapped[list["WallpaperRights"]] = relationship(
        foreign_keys="WallpaperRights.submitted_by",
        back_populates="submitted_by_user",
    )

    reviewed_rights_records: Mapped[list["WallpaperRights"]] = relationship(
        foreign_keys="WallpaperRights.reviewed_by",
        back_populates="reviewer",
    )

    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    recovery_codes: Mapped[list["UserMfaRecoveryCode"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    permission_overrides: Mapped[list["UserPermissionOverride"]] = relationship(
        foreign_keys="UserPermissionOverride.user_id",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<User username={self.username!r}>"
