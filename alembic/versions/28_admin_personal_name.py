"""Add a separate personal name for admin accounts."""

from alembic import op
import sqlalchemy as sa


revision = "28_admin_personal_name"
down_revision = "27_inherit_admin_org_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("personal_name", sa.String(length=150), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "personal_name")
