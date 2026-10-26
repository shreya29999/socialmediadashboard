"""add footer url to user profiles"""
from alembic import op
import sqlalchemy as sa
revision="f7ba3b1f4985"; down_revision="87968abc51c2"; branch_labels=None; depends_on=None
def upgrade(): op.add_column("user_profiles", sa.Column("footer_url", sa.String(500), nullable=True))
def downgrade(): op.drop_column("user_profiles","footer_url")
