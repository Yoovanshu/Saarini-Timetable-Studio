"""Students of other colleges: a count beside each strength (sections and groups, off by default).

Written by hand like 0007: two op.add_column calls with a plain string default of 0, which means
"no student of another college", so an existing database behaves exactly as before. `strength`
stays the total (lectures, hall sizes); the department's own students are strength minus this.
Idempotent: a database that already has a column (for example one made from the current models) is
left alone, so running the migration twice, or on a fresh database, changes nothing the second time.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in ("sections", "groups"):
        if not _has_column(table, "outside_strength"):
            op.add_column(
                table,
                sa.Column("outside_strength", sa.Integer(), nullable=False, server_default="0"),
            )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
