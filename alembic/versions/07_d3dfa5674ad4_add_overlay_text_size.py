"""add overlay text size"""
from alembic import op
import sqlalchemy as sa
revision="d3dfa5674ad4"; down_revision="aa2a0629abe1"; branch_labels=None; depends_on=None
def upgrade(): op.add_column("user_profiles", sa.Column("overlay_text_size", sa.Integer(), server_default="48", nullable=False))
def downgrade(): op.drop_column("user_profiles","overlay_text_size")
