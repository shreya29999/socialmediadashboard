"""add overlay text branding"""
from alembic import op
import sqlalchemy as sa
revision="fa2418e7ca63"; down_revision="f7ba3b1f4985"; branch_labels=None; depends_on=None
def upgrade():
    op.add_column("user_profiles", sa.Column("overlay_text", sa.String(500), nullable=True))
    op.add_column("user_profiles", sa.Column("overlay_position", sa.String(50), server_default="bottom-center", nullable=False))
def downgrade():
    op.drop_column("user_profiles","overlay_position"); op.drop_column("user_profiles","overlay_text")
