"""Add a profile image URL to user accounts."""

from alembic import op
import sqlalchemy as sa


revision = "30_user_profile_image"
down_revision = "29_post_template_brand"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("profile_image", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "profile_image")
