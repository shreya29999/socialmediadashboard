"""Add first login onboarding state to user accounts."""
from alembic import op
import sqlalchemy as sa

revision = "31_account_onboarding"
down_revision = "30_user_profile_image"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("onboarding_otp_hash", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("onboarding_otp_expires_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("onboarding_token_hash", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("onboarding_token_expires_at", sa.DateTime(), nullable=True))
    op.alter_column("users", "must_change_password", server_default=None)

def downgrade() -> None:
    op.drop_column("users", "onboarding_token_expires_at")
    op.drop_column("users", "onboarding_token_hash")
    op.drop_column("users", "onboarding_otp_expires_at")
    op.drop_column("users", "onboarding_otp_hash")
    op.drop_column("users", "must_change_password")
