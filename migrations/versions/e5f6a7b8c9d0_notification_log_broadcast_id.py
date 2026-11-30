"""notification_log: broadcast_id (which broadcast a push row belongs to)

Revision ID: e5f6a7b8c9d0
Revises: d0e1f2a3b4c5
Create Date: 2026-11-30 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5f6a7b8c9d0'
down_revision: Union[str, None] = 'd0e1f2a3b4c5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Lets the history view regenerate a broadcast's text on demand instead of
    # storing message bodies. Plain column, not a FK (same reasoning as
    # invite_id): the send history must not depend on the broadcast row living.
    with op.batch_alter_table('notification_log', schema=None) as batch_op:
        batch_op.add_column(sa.Column('broadcast_id', sa.Integer(), nullable=True))
        batch_op.create_index(
            'ix_notification_log_broadcast_id', ['broadcast_id'], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table('notification_log', schema=None) as batch_op:
        batch_op.drop_index('ix_notification_log_broadcast_id')
        batch_op.drop_column('broadcast_id')
