"""broadcast.recipient_ids + broadcast.token

Revision ID: b0c1d2e3f4a5
Revises: a9b0c1d2e3f4
Create Date: 2026-12-22 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b0c1d2e3f4a5'
down_revision: Union[str, None] = 'a9b0c1d2e3f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('broadcast', sa.Column('recipient_ids', sa.String(), nullable=True))
    op.add_column('broadcast', sa.Column('token', sa.String(), nullable=True))
    # Several NULLs are fine in a unique index: older rows have no token.
    op.create_index('ix_broadcast_token', 'broadcast', ['token'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_broadcast_token', table_name='broadcast')
    op.drop_column('broadcast', 'token')
    op.drop_column('broadcast', 'recipient_ids')
