"""add brand id to social accounts unique constraint"""
from alembic import op
revision="4a255124e4f3"; down_revision="fd3268337be6"; branch_labels=None; depends_on=None
def upgrade():
    op.drop_constraint("uq_social_accounts_user_platform_page","social_accounts",type_="unique")
    op.create_unique_constraint("uq_social_accounts_user_brand_platform_page","social_accounts",["user_id","brand_id","platform","page_id"])
def downgrade():
    op.drop_constraint("uq_social_accounts_user_brand_platform_page","social_accounts",type_="unique")
    op.create_unique_constraint("uq_social_accounts_user_platform_page","social_accounts",["user_id","platform","page_id"])
