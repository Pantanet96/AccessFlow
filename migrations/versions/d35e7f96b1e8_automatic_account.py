"""app_user.is_automatic

Revision ID: d35e7f96b1e8
Revises: c24d6e85a0d7
Create Date: 2026-12-25 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd35e7f96b1e8'
down_revision: Union[str, None] = 'c24d6e85a0d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column(
        'is_automatic', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('app_user', 'is_automatic')
