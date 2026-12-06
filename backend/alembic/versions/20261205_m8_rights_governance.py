"""Add M8 artwork submission info_requested state and rights revocation/evidence metadata.

Revision ID: 20261205_m8_rights_governance
Revises: 20261204_m4_granular_rbac
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261205_m8_rights_governance"
down_revision: Union[str, None] = "20261204_m4_granular_rbac"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_wallpapers_valid_submission_status"), "wallpapers", type_="check")
    op.create_check_constraint(
        op.f("ck_wallpapers_valid_submission_status"),
        "wallpapers",
        "submission_status IN ('pending', 'info_requested', 'approved', 'rejected')",
    )

    op.add_column("wallpaper_rights", sa.Column("evidence_summary", sa.Text(), nullable=True))
    op.add_column("wallpaper_rights", sa.Column("revoked_by", sa.Uuid(), nullable=True))
    op.add_column("wallpaper_rights", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("wallpaper_rights", sa.Column("revocation_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_wallpaper_rights_revoked_by_users",
        "wallpaper_rights",
        "users",
        ["revoked_by"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_wallpaper_rights_revoked_by_users", "wallpaper_rights", type_="foreignkey")
    op.drop_column("wallpaper_rights", "revocation_reason")
    op.drop_column("wallpaper_rights", "revoked_at")
    op.drop_column("wallpaper_rights", "revoked_by")
    op.drop_column("wallpaper_rights", "evidence_summary")

    op.execute(
        "UPDATE wallpapers SET submission_status = 'pending' WHERE submission_status = 'info_requested'"
    )
    op.drop_constraint(op.f("ck_wallpapers_valid_submission_status"), "wallpapers", type_="check")
    op.create_check_constraint(
        op.f("ck_wallpapers_valid_submission_status"),
        "wallpapers",
        "submission_status IN ('pending', 'approved', 'rejected')",
    )
