"""notes_labels

Revision ID: 6c8d0e2f4a71
Revises: 5b7c9d1e3f60
Create Date: 2026-12-22 21:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '6c8d0e2f4a71'
down_revision: Union[str, None] = '5b7c9d1e3f60'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'user_note',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('author_id', sa.Integer(), nullable=True),
        sa.Column('text', sa.String(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id']),
        sa.ForeignKeyConstraint(['author_id'], ['app_user.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_user_note_user_id', 'user_note', ['user_id'])
    op.create_table(
        'label',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_label_name', 'label', ['name'], unique=True)
    op.create_table(
        'user_label',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('label_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id']),
        sa.ForeignKeyConstraint(['label_id'], ['label.id']),
        sa.PrimaryKeyConstraint('user_id', 'label_id'),
    )
    op.create_index('ix_user_label_label_id', 'user_label', ['label_id'])


def downgrade() -> None:
    op.drop_index('ix_user_label_label_id', table_name='user_label')
    op.drop_table('user_label')
    op.drop_index('ix_label_name', table_name='label')
    op.drop_table('label')
    op.drop_index('ix_user_note_user_id', table_name='user_note')
    op.drop_table('user_note')
