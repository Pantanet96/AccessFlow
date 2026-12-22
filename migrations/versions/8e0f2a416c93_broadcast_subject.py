"""broadcast.subject

Revision ID: 8e0f2a416c93
Revises: 7d9e1f305b82
Create Date: 2026-12-22 23:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8e0f2a416c93'
down_revision: Union[str, None] = '7d9e1f305b82'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('broadcast', sa.Column('subject', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('broadcast', 'subject')
