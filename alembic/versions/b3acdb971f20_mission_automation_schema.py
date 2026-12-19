"""Add mission automation schema.

Revision ID: b3acdb971f20
Revises: 45fb4e555ab0
"""

import sqlalchemy as sa
from alembic import op

revision = 'b3acdb971f20'
down_revision = '45fb4e555ab0'
branch_labels = None
depends_on = None

iteration_status = sa.Enum('PENDING', 'RUNNING', 'PASSED', 'INFO', 'FAILED', name='status')


def upgrade() -> None:
    # Backfill existing rows using the same defaults as the ORM.
    op.add_column('mission_types', sa.Column('short_name', sa.String(8), nullable=False, server_default='UNKNOWN'))
    op.alter_column('mission_types', 'short_name', server_default=None)
    op.add_column('mission_iterations', sa.Column('archived', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column('mission_iterations', 'archived', server_default=None)
    op.create_table(
        'iteration_tests',
        sa.Column('iteration', sa.Integer(), nullable=False),
        sa.Column('test_name', sa.String(32), nullable=False),
        sa.Column('status', iteration_status, nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(['iteration'], ['mission_iterations.id'], name='iteration_test_name'),
        sa.PrimaryKeyConstraint('iteration', 'test_name', name='iteration_tests_pk'),
    )


def downgrade() -> None:
    op.drop_table('iteration_tests')
    iteration_status.drop(op.get_bind())
    op.drop_column('mission_iterations', 'archived')
    op.drop_column('mission_types', 'short_name')
