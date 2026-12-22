"""The longest wait a teacher should have between two classes on a day (off until chosen).

Written by hand like 0004: one op.add_column with a plain string default. 0 means no limit, so an
existing term behaves exactly as before.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "solver_settings",
        sa.Column("max_teacher_gap", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
