"""api_key.allow_danger, api_request

Revision ID: b13c5d749fc6
Revises: a02b4c638eb5
Create Date: 2026-12-23 20:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b13c5d749fc6'
down_revision: Union[str, None] = 'a02b4c638eb5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('api_key', sa.Column(
        'allow_danger', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        'api_request',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('idempotency_key', sa.String(), nullable=False),
        sa.Column('fingerprint', sa.String(), nullable=False),
        sa.Column('status', sa.Integer(), nullable=True),
        sa.Column('response', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_api_request_idempotency_key', 'api_request', ['idempotency_key'], unique=True)
    op.create_index('ix_api_request_created_at', 'api_request', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_api_request_created_at', table_name='api_request')
    op.drop_index('ix_api_request_idempotency_key', table_name='api_request')
    op.drop_table('api_request')
    op.drop_column('api_key', 'allow_danger')
