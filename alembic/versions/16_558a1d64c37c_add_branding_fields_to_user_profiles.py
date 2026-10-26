"""add branding fields to user_profiles"""
from alembic import op
import sqlalchemy as sa
revision="558a1d64c37c"; down_revision="46ec2c316048"; branch_labels=None; depends_on=None
def upgrade():
    for name,default in [("logo_size","60"),("logo_position_x","4"),("logo_position_y","4"),("footer_height","60"),("footer_width","100"),("footer_position_x","0"),("footer_position_y","0")]:
        op.add_column("user_profiles",sa.Column(name,sa.Integer(),nullable=True,server_default=default))
    op.add_column("user_profiles",sa.Column("overlay_color",sa.String(20),nullable=True,server_default="#ffffff"))
def downgrade():
    for name in ["overlay_color","footer_position_y","footer_position_x","footer_width","footer_height","logo_position_y","logo_position_x","logo_size"]:
        op.drop_column("user_profiles",name)
