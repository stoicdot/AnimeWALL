"""Add collections, favorites, downloads, newsletter and moderation fields.

Revision ID: 20261118_animewall_features
Revises: c9bfe7692597
Create Date: 2026-11-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261118_animewall_features"
down_revision: Union[str, None] = "c9bfe7692597"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("wallpapers", sa.Column("submission_status", sa.String(length=16), nullable=True))
    op.add_column("wallpapers", sa.Column("moderated_by", sa.Uuid(), nullable=True))
    op.add_column("wallpapers", sa.Column("moderated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("wallpapers", sa.Column("moderation_notes", sa.Text(), nullable=True))
    op.execute("UPDATE wallpapers SET submission_status = CASE WHEN is_active = true AND rights_verified = true THEN 'approved' ELSE 'pending' END")
    op.alter_column("wallpapers", "submission_status", nullable=False, server_default=sa.text("'pending'"))
    op.create_foreign_key("fk_wallpapers_moderated_by_users", "wallpapers", "users", ["moderated_by"], ["id"], ondelete="SET NULL")
    op.create_check_constraint(op.f("ck_wallpapers_valid_submission_status"), "wallpapers", "submission_status IN ('pending', 'approved', 'rejected')")
    op.create_index("ix_wallpapers_submission_status", "wallpapers", ["submission_status"])

    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("kanji", sa.String(80), nullable=True),
        sa.Column("subtitle", sa.String(180), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("curator_note", sa.Text(), nullable=True),
        sa.Column("cover_path", sa.String(500), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("sort_order >= 0", name=op.f("ck_collections_nonnegative_sort_order")),
        sa.PrimaryKeyConstraint("id", name="pk_collections"),
        sa.UniqueConstraint("slug", name="uq_collections_slug"),
    )
    op.create_index("ix_collections_slug", "collections", ["slug"])

    op.create_table(
        "collection_wallpapers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("wallpaper_id", sa.Uuid(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint("sort_order >= 0", name=op.f("ck_collection_wallpapers_nonnegative_sort_order")),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["wallpaper_id"], ["wallpapers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_collection_wallpapers"),
        sa.UniqueConstraint("collection_id", "wallpaper_id", name="uq_collection_wallpaper"),
    )
    op.create_index("ix_collection_wallpapers_collection_id", "collection_wallpapers", ["collection_id"])
    op.create_index("ix_collection_wallpapers_wallpaper_id", "collection_wallpapers", ["wallpaper_id"])

    op.create_table(
        "favorites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("wallpaper_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["wallpaper_id"], ["wallpapers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_favorites"),
        sa.UniqueConstraint("user_id", "wallpaper_id", name="uq_favorite_user_wallpaper"),
    )
    op.create_index("ix_favorites_user_id", "favorites", ["user_id"])
    op.create_index("ix_favorites_wallpaper_id", "favorites", ["wallpaper_id"])

    op.create_table(
        "wallpaper_downloads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("wallpaper_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("variant", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("variant IN ('original', '2k', '1080p', 'mobile')", name=op.f("ck_wallpaper_downloads_valid_variant")),
        sa.ForeignKeyConstraint(["wallpaper_id"], ["wallpapers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_wallpaper_downloads"),
    )
    op.create_index("ix_wallpaper_downloads_wallpaper_id", "wallpaper_downloads", ["wallpaper_id"])
    op.create_index("ix_wallpaper_downloads_user_id", "wallpaper_downloads", ["user_id"])
    op.create_index("ix_wallpaper_downloads_created_at", "wallpaper_downloads", ["created_at"])

    op.create_table(
        "newsletter_subscribers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('pending', 'confirmed', 'unsubscribed')", name=op.f("ck_newsletter_subscribers_valid_status")),
        sa.PrimaryKeyConstraint("id", name="pk_newsletter_subscribers"),
        sa.UniqueConstraint("email", name="uq_newsletter_subscribers_email"),
    )
    op.create_index("ix_newsletter_subscribers_email", "newsletter_subscribers", ["email"])


def downgrade() -> None:
    op.drop_index("ix_newsletter_subscribers_email", table_name="newsletter_subscribers")
    op.drop_table("newsletter_subscribers")
    op.drop_index("ix_wallpaper_downloads_created_at", table_name="wallpaper_downloads")
    op.drop_index("ix_wallpaper_downloads_user_id", table_name="wallpaper_downloads")
    op.drop_index("ix_wallpaper_downloads_wallpaper_id", table_name="wallpaper_downloads")
    op.drop_table("wallpaper_downloads")
    op.drop_index("ix_favorites_wallpaper_id", table_name="favorites")
    op.drop_index("ix_favorites_user_id", table_name="favorites")
    op.drop_table("favorites")
    op.drop_index("ix_collection_wallpapers_wallpaper_id", table_name="collection_wallpapers")
    op.drop_index("ix_collection_wallpapers_collection_id", table_name="collection_wallpapers")
    op.drop_table("collection_wallpapers")
    op.drop_index("ix_collections_slug", table_name="collections")
    op.drop_table("collections")
    op.drop_index("ix_wallpapers_submission_status", table_name="wallpapers")
    op.drop_constraint(op.f("ck_wallpapers_valid_submission_status"), "wallpapers", type_="check")
    op.drop_constraint("fk_wallpapers_moderated_by_users", "wallpapers", type_="foreignkey")
    op.drop_column("wallpapers", "moderation_notes")
    op.drop_column("wallpapers", "moderated_at")
    op.drop_column("wallpapers", "moderated_by")
    op.drop_column("wallpapers", "submission_status")
