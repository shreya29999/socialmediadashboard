"""Store published social post URLs on targets."""

from alembic import op
import sqlalchemy as sa


revision = "33_published_url_post_targets"
down_revision = "32_temporary_password_expiry"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("post_targets", sa.Column("published_url", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("post_targets", "published_url")
