"""Halls kept for extra tutorials, and the teachers who may teach in them (both off by default).

Written by hand like 0003: two op.add_column calls with a plain string default of 0, which means
"no", so an existing database behaves exactly as before (no hall is reserved, so the teacher flag
is never looked at). Running it on a database that already has the columns is not possible through
Alembic (it records the revision), and the columns are plain additions, so nothing is rebuilt.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "halls",
        sa.Column("reserved_for_tutorials", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.add_column(
        "teachers",
        sa.Column("can_use_reserved_halls", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
