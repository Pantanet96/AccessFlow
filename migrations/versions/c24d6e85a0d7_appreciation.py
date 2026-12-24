"""appreciation, app_user.last_viewed_at and viewings_checked_at

Revision ID: c24d6e85a0d7
Revises: b13c5d749fc6
Create Date: 2026-12-24 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c24d6e85a0d7'
down_revision: Union[str, None] = 'b13c5d749fc6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'appreciation',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('library', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        *(sa.Column(c, sa.Integer(), nullable=True)
          for c in ('score', 'watch', 'back', 'goon', 'fresh')),
        *(sa.Column(c, sa.Integer(), nullable=False)
          for c in ('people', 'watchers', 'plays', 'new_titles')),
        sa.UniqueConstraint('day', 'library'),
    )
    op.add_column('app_user', sa.Column('last_viewed_at', sa.DateTime(), nullable=True))
    op.add_column('app_user', sa.Column('viewings_checked_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('app_user', 'viewings_checked_at')
    op.drop_column('app_user', 'last_viewed_at')
    op.drop_table('appreciation')
