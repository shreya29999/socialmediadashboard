"""add social_account_id to post_targets"""
from alembic import op
import sqlalchemy as sa
revision="26c2488fc2bb"; down_revision="05a14249ef9e"; branch_labels=None; depends_on=None
def upgrade():
    op.add_column("post_targets",sa.Column("social_account_id",sa.Integer(),nullable=True))
    op.create_foreign_key("fk_post_targets_social_account","post_targets","social_accounts",["social_account_id"],["id"],ondelete="SET NULL")
def downgrade():
    op.drop_constraint("fk_post_targets_social_account","post_targets",type_="foreignkey"); op.drop_column("post_targets","social_account_id")
