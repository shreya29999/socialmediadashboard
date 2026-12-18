"""Add expiry timestamp for generated onboarding passwords."""
from alembic import op
import sqlalchemy as sa

revision = "32_temporary_password_expiry"
down_revision = "31_account_onboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("temporary_password_expires_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "temporary_password_expires_at")
