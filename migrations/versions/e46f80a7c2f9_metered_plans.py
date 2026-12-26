"""plans by the hour and on credit, simultaneous streams

Revision ID: e46f80a7c2f9
Revises: d35e7f96b1e8
Create Date: 2026-12-26 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e46f80a7c2f9'
down_revision: Union[str, None] = 'd35e7f96b1e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PLAN = (
    ('hours', sa.Integer(), None), ('rate_cents', sa.Integer(), None),
    ('max_streams', sa.Integer(), None),
    ('cut_sharing', sa.Boolean(), sa.false()), ('let_finish', sa.Boolean(), sa.false()),
)
_SUBSCRIPTION = (
    ('balance', sa.Integer(), None), ('balance_full', sa.Integer(), None),
    ('balance_step', sa.Integer(), '0'), ('rate_cents', sa.Integer(), None),
    ('finishing', sa.String(), None),
)


def upgrade() -> None:
    for table, columns in (('plan', _PLAN), ('subscription', _SUBSCRIPTION)):
        for name, type_, default in columns:
            op.add_column(table, sa.Column(
                name, type_, nullable=default is None, server_default=default))


def downgrade() -> None:
    for table, columns in (('subscription', _SUBSCRIPTION), ('plan', _PLAN)):
        for name, _type, _default in reversed(columns):
            op.drop_column(table, name)
