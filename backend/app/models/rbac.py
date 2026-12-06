"""Database model for per-user RBAC permission grants and explicit denials."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class UserPermissionOverride(Base):
    """Per-user permission grant or explicit denial managed by Owner."""

    __tablename__ = "user_permission_overrides"

    __table_args__ = (
        CheckConstraint("effect IN ('allow', 'deny')", name="ck_user_perm_override_effect"),
        UniqueConstraint("user_id", "permission", name="uq_user_permission_override_user_perm"),
        Index("ix_user_permission_overrides_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    permission: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    effect: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    granted_by: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(
        foreign_keys=[user_id],
        back_populates="permission_overrides",
    )
