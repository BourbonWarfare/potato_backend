"""Store final mission ORBATs and index session history."""

import sqlalchemy as sa
from alembic import op

revision = '4b31ca912ce8'
down_revision = 'b3acdb971f20'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('played_missions', sa.Column('final_orbat', sa.JSON(), nullable=True))
    op.create_index('ix_played_missions_session_id', 'played_missions', ['session_id'])


def downgrade() -> None:
    op.drop_index('ix_played_missions_session_id', table_name='played_missions')
    op.drop_column('played_missions', 'final_orbat')
