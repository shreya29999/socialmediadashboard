"""add one-time email review tokens to category requests"""

from alembic import op
import sqlalchemy as sa


revision = "26_category_review_tokens"
down_revision = "25_profile_category_requests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "profile_category_requests",
        sa.Column("review_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "profile_category_requests",
        sa.Column("review_token_expires_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("profile_category_requests", "review_token_expires_at")
    op.drop_column("profile_category_requests", "review_token_hash")
