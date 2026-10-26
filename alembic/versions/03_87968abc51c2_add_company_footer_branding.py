"""add company footer branding"""
from alembic import op
import sqlalchemy as sa
revision="87968abc51c2"; down_revision="42077555fae4"; branch_labels=None; depends_on=None
def upgrade():
    op.add_column("user_profiles", sa.Column("footer_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("user_profiles", sa.Column("footer_text", sa.String(500), nullable=True))
def downgrade():
    op.drop_column("user_profiles","footer_text"); op.drop_column("user_profiles","footer_enabled")
