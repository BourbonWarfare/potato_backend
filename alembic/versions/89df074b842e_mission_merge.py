"""Keep retired mission UUIDs as permanent merge aliases."""

import sqlalchemy as sa
from alembic import op

revision = '89df074b842e'
down_revision = '2ddec46f823d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('missions', sa.Column('status', sa.String(9), nullable=False, server_default='active'))
    op.create_check_constraint('mission_status', 'missions', "status IN ('active', 'merged', 'abandoned')")
    op.create_table(
        'mission_merges',
        sa.Column('source_mission_id', sa.Integer(), sa.ForeignKey('missions.id', ondelete='RESTRICT'), primary_key=True),
        sa.Column('destination_mission_id', sa.Integer(), sa.ForeignKey('missions.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('is_primary', sa.Boolean(), nullable=False),
        sa.CheckConstraint('source_mission_id <> destination_mission_id', name='mission_merge_no_self_link'),
    )
    op.create_index('ix_mission_merges_destination_mission_id', 'mission_merges', ['destination_mission_id'])
    op.create_index(
        'mission_merge_one_primary', 'mission_merges', ['destination_mission_id'], unique=True, postgresql_where=sa.text('is_primary')
    )


def downgrade() -> None:
    op.drop_table('mission_merges')
    op.drop_constraint('mission_status', 'missions', type_='check')
    op.drop_column('missions', 'status')
