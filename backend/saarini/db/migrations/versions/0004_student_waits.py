"""The longest wait a student should have between two classes on a day.

Written by hand like 0002 and 0003: one op.add_column with a plain string default.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "solver_settings",
        sa.Column("max_student_gap", sa.Integer(), nullable=False, server_default="2"),
    )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
