"""add admin-reviewed user profile categories"""

from alembic import op
import sqlalchemy as sa


revision = "25_profile_category_requests"
down_revision = "24_password_reset_admin_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "profile_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category_type", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("normalized_name", sa.String(length=80), nullable=False),
        sa.Column(
            "parent_category_id",
            sa.Integer(),
            sa.ForeignKey("profile_categories.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("parent_category_name", sa.String(length=80), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_profile_categories_id", "profile_categories", ["id"]
    )
    op.create_index(
        "uq_profile_categories_owner_type_name",
        "profile_categories",
        ["owner_user_id", "category_type", "normalized_name"],
        unique=True,
    )

    op.create_table(
        "profile_category_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "admin_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category_type", sa.String(length=20), nullable=False),
        sa.Column("request_type", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("normalized_name", sa.String(length=80), nullable=False),
        sa.Column(
            "parent_category_id",
            sa.Integer(),
            sa.ForeignKey("profile_categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("parent_category_name", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column(
            "reviewed_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_profile_category_requests_id", "profile_category_requests", ["id"]
    )
    op.create_index(
        "ix_profile_category_requests_admin_status",
        "profile_category_requests",
        ["admin_id", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_profile_category_requests_admin_status",
        table_name="profile_category_requests",
    )
    op.drop_index(
        "ix_profile_category_requests_id", table_name="profile_category_requests"
    )
    op.drop_table("profile_category_requests")
    op.drop_index(
        "uq_profile_categories_owner_type_name", table_name="profile_categories"
    )
    op.drop_index("ix_profile_categories_id", table_name="profile_categories")
    op.drop_table("profile_categories")
