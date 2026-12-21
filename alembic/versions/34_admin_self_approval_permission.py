"""Add superadmin controlled admin post self approval permission."""

from alembic import op
import sqlalchemy as sa


revision = "34_admin_self_approval"
down_revision = "33_published_url_post_targets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("can_self_approve_posts", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("users", "can_self_approve_posts")
