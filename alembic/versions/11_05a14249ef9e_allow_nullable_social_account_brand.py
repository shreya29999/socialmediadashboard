"""allow nullable social account brand"""
from alembic import op
import sqlalchemy as sa
revision="05a14249ef9e"; down_revision="da2aeb18e963"; branch_labels=None; depends_on=None
def upgrade(): op.alter_column("social_accounts","brand_id",existing_type=sa.Integer(),nullable=True)
def downgrade(): op.alter_column("social_accounts","brand_id",existing_type=sa.Integer(),nullable=False)
