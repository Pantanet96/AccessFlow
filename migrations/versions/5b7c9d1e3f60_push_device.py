"""push_device

Revision ID: 5b7c9d1e3f60
Revises: b0c1d2e3f4a5
Create Date: 2026-12-22 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5b7c9d1e3f60'
down_revision: Union[str, None] = 'b0c1d2e3f4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'push_device',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('endpoint', sa.String(), nullable=False),
        sa.Column('p256dh', sa.String(), nullable=False),
        sa.Column('auth', sa.String(), nullable=False),
        sa.Column('key_id', sa.String(), nullable=False),
        sa.Column('label', sa.String(), nullable=False),
        sa.Column('paused', sa.Boolean(), nullable=False),
        sa.Column('gone', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_push_device_user_id', 'push_device', ['user_id'])
    op.create_index('ix_push_device_endpoint', 'push_device', ['endpoint'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_push_device_endpoint', table_name='push_device')
    op.drop_index('ix_push_device_user_id', table_name='push_device')
    op.drop_table('push_device')
