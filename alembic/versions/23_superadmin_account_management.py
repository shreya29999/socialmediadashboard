"""add account status, session versioning, and account audit log"""

from alembic import op
import sqlalchemy as sa


revision = "23_superadmin_account_management"
down_revision = "22_add_password_reset_fields"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("deleted_at", sa.DateTime(), nullable=True))
    op.add_column(
        "users",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "users",
        sa.Column("auth_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "account_management_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "actor_user_id", sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("actor_email", sa.String(length=255), nullable=False),
        sa.Column("target_user_id", sa.Integer(), nullable=False),
        sa.Column("target_email", sa.String(length=255), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("old_value", sa.String(length=100), nullable=True),
        sa.Column("new_value", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_account_management_audit_logs_id",
        "account_management_audit_logs", ["id"],
    )
    op.create_index(
        "ix_account_management_audit_logs_target_user_id",
        "account_management_audit_logs", ["target_user_id"],
    )


def downgrade():
    op.drop_index(
        "ix_account_management_audit_logs_target_user_id",
        table_name="account_management_audit_logs",
    )
    op.drop_index(
        "ix_account_management_audit_logs_id",
        table_name="account_management_audit_logs",
    )
    op.drop_table("account_management_audit_logs")
    op.drop_column("users", "auth_version")
    op.drop_column("users", "is_active")
    op.drop_column("users", "deleted_at")
