"""Persist mission categories independently of numeric tags."""

import sqlalchemy as sa
from alembic import op

revision = '2ddec46f823d'
down_revision = '4b31ca912ce8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('mission_types', sa.Column('category', sa.String(12), nullable=False, server_default='unclassified'))
    op.create_check_constraint('mission_category', 'mission_types', "category IN ('coop', 'tvt', 'unclassified')")
    # Backfill clear existing names; do not infer from installation-specific numeric tags.
    op.execute(r"""
        WITH classifications AS (
            SELECT id, name ~* '\m(co[ -]?op(erative)?)\M' AS coop,
                       name ~* '\m(tvt|team[ -]+vs[ -]+team)\M' AS tvt
            FROM mission_types
        )
        UPDATE mission_types AS types
        SET category = CASE WHEN classifications.coop THEN 'coop' ELSE 'tvt' END
        FROM classifications
        WHERE types.id = classifications.id AND classifications.coop <> classifications.tvt
    """)


def downgrade() -> None:
    op.drop_constraint('mission_category', 'mission_types', type_='check')
    op.drop_column('mission_types', 'category')
