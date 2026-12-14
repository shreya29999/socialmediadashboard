"""require admin approval before sending password reset links"""

from alembic import op
import sqlalchemy as sa


revision = "24_password_reset_admin_approval"
down_revision = "23_superadmin_account_management"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_reset_approval_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("password_reset_approval_expires_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("password_reset_approval_admin_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "password_reset_approval_admin_id")
    op.drop_column("users", "password_reset_approval_expires_at")
    op.drop_column("users", "password_reset_approval_token_hash")
