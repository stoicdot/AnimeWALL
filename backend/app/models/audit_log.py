"""Persistent security audit log model for admin privilege and account changes."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.models.base import Base

_AUDIT_JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


class AdminAuditLog(Base):
    """Immutable audit record of privilege, role, and account-security changes."""

    __tablename__ = "admin_audit_logs"

    __table_args__ = (
        Index("ix_admin_audit_logs_actor_user_id", "actor_user_id"),
        Index("ix_admin_audit_logs_target_user_id", "target_user_id"),
        Index("ix_admin_audit_logs_action", "action"),
        Index("ix_admin_audit_logs_request_id", "request_id"),
        Index("ix_admin_audit_logs_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    actor_role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    target_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    action: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    request_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    before_state: Mapped[dict[str, Any]] = mapped_column(
        _AUDIT_JSON_TYPE,
        default=dict,
        server_default=text("'{}'"),
        nullable=False,
    )

    after_state: Mapped[dict[str, Any]] = mapped_column(
        _AUDIT_JSON_TYPE,
        default=dict,
        server_default=text("'{}'"),
        nullable=False,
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
