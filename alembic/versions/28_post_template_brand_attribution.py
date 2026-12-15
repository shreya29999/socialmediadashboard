"""Persist the selected brand on post templates."""

from alembic import op
import sqlalchemy as sa


revision = "29_post_template_brand"
down_revision = "28_admin_personal_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "post_templates",
        sa.Column("brand_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_post_templates_brand_id_brands",
        "post_templates",
        "brands",
        ["brand_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_post_templates_brand_id_brands",
        "post_templates",
        type_="foreignkey",
    )
    op.drop_column("post_templates", "brand_id")
