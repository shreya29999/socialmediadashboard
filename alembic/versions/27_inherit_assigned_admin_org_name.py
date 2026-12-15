"""inherit assigned admin organization name for existing users"""

from alembic import op


revision = "27_inherit_admin_org_name"
down_revision = "26_category_review_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE users AS managed_user
        SET org_name = assigned_admin.org_name
        FROM users AS assigned_admin
        WHERE managed_user.admin_id = assigned_admin.id
          AND assigned_admin.role = 'admin'
          AND managed_user.org_name IS NULL
          AND assigned_admin.org_name IS NOT NULL
        """
    )


def downgrade() -> None:
    # This data migration cannot safely distinguish inherited names from
    # organization names subsequently edited by a user or administrator.
    pass
