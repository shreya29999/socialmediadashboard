"""allow multiple social accounts"""
from alembic import op
import sqlalchemy as sa
revision="a95eb1149b56"; down_revision="d3dfa5674ad4"; branch_labels=None; depends_on=None
def upgrade():
    bind=op.get_bind()
    result=bind.execute(sa.text("""SELECT conname FROM pg_constraint WHERE conrelid='social_accounts'::regclass AND contype='u' AND pg_get_constraintdef(oid)='UNIQUE (user_id, platform)'"""))
    old=result.scalar_one_or_none()
    if old: op.drop_constraint(old,"social_accounts",type_="unique")
    op.create_unique_constraint("uq_social_accounts_user_platform_page","social_accounts",["user_id","platform","page_id"])
def downgrade():
    op.drop_constraint("uq_social_accounts_user_platform_page","social_accounts",type_="unique")
    op.create_unique_constraint("social_accounts_user_id_platform_key","social_accounts",["user_id","platform"])
