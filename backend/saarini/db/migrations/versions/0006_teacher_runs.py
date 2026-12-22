"""Teachers' runs of consecutive periods: three settings per term (all off for an existing term).

Written by hand like 0005: three op.add_column calls with a plain string default of 0, which means
"off", so an existing term behaves exactly as before. Terms created after this start with the
defaults set in the model (`DEFAULT_TEACHER_BREAK_AFTER` and friends).

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for name in ("teacher_break_after", "teacher_run_max", "teacher_day_soft"):
        op.add_column(
            "solver_settings",
            sa.Column(name, sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
