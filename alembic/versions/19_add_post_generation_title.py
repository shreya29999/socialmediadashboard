"""persist the original post generation title"""
from alembic import op
import sqlalchemy as sa

revision = "19_post_generation_title"
down_revision = "18_admin_requested_at"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "post_templates",
        sa.Column("generation_title", sa.String(length=500), nullable=True),
    )


def downgrade():
    op.drop_column("post_templates", "generation_title")