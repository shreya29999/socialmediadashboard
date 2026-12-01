"""allow draft posts to have no scheduled time"""
from alembic import op
import sqlalchemy as sa

revision = "17_draft_scheduled_at_nullable"
down_revision = "558a1d64c37c"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "scheduled_posts",
        "scheduled_at",
        existing_type=sa.DateTime(),
        nullable=True,
    )


def downgrade():
    op.execute(
        "UPDATE scheduled_posts "
        "SET scheduled_at = created_at "
        "WHERE scheduled_at IS NULL"
    )
    op.alter_column(
        "scheduled_posts",
        "scheduled_at",
        existing_type=sa.DateTime(),
        nullable=False,
    )
