"""temp_library

Revision ID: 7d9e1f305b82
Revises: 6c8d0e2f4a71
Create Date: 2026-12-22 23:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7d9e1f305b82'
down_revision: Union[str, None] = '6c8d0e2f4a71'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'temp_library',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('until', sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'title'),
    )
    op.create_index('ix_temp_library_user_id', 'temp_library', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_temp_library_user_id', table_name='temp_library')
    op.drop_table('temp_library')
