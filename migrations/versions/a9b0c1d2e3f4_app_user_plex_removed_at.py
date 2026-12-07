"""app_user.plex_removed_at

Revision ID: a9b0c1d2e3f4
Revises: e5f6a7b8c9d0
Create Date: 2026-12-07 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9b0c1d2e3f4'
down_revision: Union[str, None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Plain ADD COLUMN, nullable: no app_user rebuild (inbound FKs).
    op.add_column('app_user', sa.Column('plex_removed_at', sa.DateTime(), nullable=True))
    # Backfill from the audit log: users already removed from Plex (and still
    # off) must not trigger a "remove this user" reminder on the first scan.
    op.execute(
        """
        UPDATE app_user SET plex_removed_at = (
            SELECT MAX(a.created_at) FROM audit_log a
            WHERE a.action = 'remove_from_plex' AND a.target_type = 'app_user'
              AND a.target_id = CAST(app_user.id AS TEXT)
        )
        WHERE access_suspended = 1 AND EXISTS (
            SELECT 1 FROM audit_log a
            WHERE a.action = 'remove_from_plex' AND a.target_type = 'app_user'
              AND a.target_id = CAST(app_user.id AS TEXT)
        )
        """
    )


def downgrade() -> None:
    op.drop_column('app_user', 'plex_removed_at')
