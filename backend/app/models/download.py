"""Download link issuance audit records."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WallpaperDownload(Base):
    __tablename__ = "wallpaper_downloads"
    __table_args__ = (CheckConstraint("variant IN ('original', '2k', '1080p', 'mobile')", name="valid_variant"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    wallpaper_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("wallpapers.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    variant: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
