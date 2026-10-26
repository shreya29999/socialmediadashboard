"""widen persona industry tone audience to Text"""
from alembic import op
import sqlalchemy as sa
revision="46ec2c316048"; down_revision="4a255124e4f3"; branch_labels=None; depends_on=None
def upgrade():
    for c,l in [("persona",50),("industry",100),("tone",50),("audience",100)]:
        op.alter_column("user_profiles",c,existing_type=sa.VARCHAR(length=l),type_=sa.Text(),existing_nullable=True)
def downgrade():
    for c,l in [("persona",50),("industry",100),("tone",50),("audience",100)]:
        op.alter_column("user_profiles",c,existing_type=sa.Text(),type_=sa.VARCHAR(length=l),existing_nullable=True)
