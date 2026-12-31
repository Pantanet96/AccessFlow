"""api_key

Revision ID: a02b4c638eb5
Revises: 9f1a3b527da4
Create Date: 2026-12-23 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a02b4c638eb5'
down_revision: Union[str, None] = '9f1a3b527da4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'api_key',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(), nullable=False, unique=True),
        sa.Column('scope', sa.String(), nullable=False),
        sa.Column('prefix', sa.String(), nullable=False),
        sa.Column('key_hash', sa.String(), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('app_user.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=True),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.Column('last_used_ip', sa.String(), nullable=True),
    )
    op.create_index('ix_api_key_key_hash', 'api_key', ['key_hash'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_api_key_key_hash', table_name='api_key')
    op.drop_table('api_key')
