"""subscription.wont_renew, plan.offer_after_trial

Revision ID: 9f1a3b527da4
Revises: 8e0f2a416c93
Create Date: 2026-12-23 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9f1a3b527da4'
down_revision: Union[str, None] = '8e0f2a416c93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('subscription', sa.Column(
        'wont_renew', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('plan', sa.Column(
        'offer_after_trial', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('plan', 'offer_after_trial')
    op.drop_column('subscription', 'wont_renew')
