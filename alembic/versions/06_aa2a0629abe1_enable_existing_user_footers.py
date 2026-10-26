"""enable existing user footers"""
from alembic import op
revision="aa2a0629abe1"; down_revision="fa2418e7ca63"; branch_labels=None; depends_on=None
def upgrade(): op.execute("UPDATE user_profiles SET footer_enabled = TRUE WHERE footer_url IS NOT NULL;")
def downgrade(): op.execute("UPDATE user_profiles SET footer_enabled = FALSE WHERE footer_url IS NOT NULL;")
