"""Curated wallpaper collections and their wallpaper links."""
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Collection(Base, TimestampMixin):
    __tablename__ = "collections"
    __table_args__ = (CheckConstraint("sort_order >= 0", name="nonnegative_sort_order"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    kanji: Mapped[str | None] = mapped_column(String(80))
    subtitle: Mapped[str | None] = mapped_column(String(180))
    description: Mapped[str | None] = mapped_column(Text)
    curator_note: Mapped[str | None] = mapped_column(Text)
    cover_path: Mapped[str | None] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))

    wallpaper_links: Mapped[list["CollectionWallpaper"]] = relationship(
        back_populates="collection", cascade="all, delete-orphan", order_by="CollectionWallpaper.sort_order"
    )


class CollectionWallpaper(Base):
    __tablename__ = "collection_wallpapers"
    __table_args__ = (
        UniqueConstraint("collection_id", "wallpaper_id", name="uq_collection_wallpaper"),
        CheckConstraint("sort_order >= 0", name="nonnegative_sort_order"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    collection_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True)
    wallpaper_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("wallpapers.id", ondelete="CASCADE"), nullable=False, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))

    collection: Mapped[Collection] = relationship(back_populates="wallpaper_links")
    wallpaper: Mapped["Wallpaper"] = relationship()
