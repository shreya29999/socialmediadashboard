"""add database guard for one superadmin"""

from alembic import op
import sqlalchemy as sa


revision = "21_one_superadmin_per_platform"
down_revision = "20_track_post_regenerations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_users_one_superadmin",
        "users",
        ["role"],
        unique=True,
        postgresql_where=sa.text("role = 'superadmin'"),
    )


def downgrade() -> None:
    op.drop_index("uq_users_one_superadmin", table_name="users")
