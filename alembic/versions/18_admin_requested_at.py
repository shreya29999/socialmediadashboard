"""track when admin approval was requested"""
from alembic import op
import sqlalchemy as sa

revision = "18_admin_requested_at"
down_revision = "17_draft_scheduled_at_nullable"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "scheduled_posts",
        sa.Column("admin_requested_at", sa.DateTime(), nullable=True),
    )


def downgrade():
    op.drop_column("scheduled_posts", "admin_requested_at")
