"""track successful AI post regenerations"""
from alembic import op
import sqlalchemy as sa


revision = "20_track_post_regenerations"
down_revision = "19_post_generation_title"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "scheduled_posts",
        sa.Column(
            "regeneration_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )


def downgrade():
    op.drop_column("scheduled_posts", "regeneration_count")
