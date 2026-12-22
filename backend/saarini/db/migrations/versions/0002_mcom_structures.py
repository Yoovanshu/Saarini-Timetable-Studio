"""M.Com structures: tracks, automatic groups, cabins and subject totals.

Written by hand on purpose: op.add_column with plain string defaults only. A batch operation with
an expression default rebuilds the table, and foreign keys then cascade-delete its child rows.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "cohorts", sa.Column("tutorial_halls", sa.JSON(), nullable=False, server_default="[]")
    )
    op.add_column(
        "cohorts",
        sa.Column("tutorial_cabin_allowed", sa.Boolean(), nullable=False, server_default="1"),
    )
    op.add_column("cohorts", sa.Column("track_rules", sa.JSON(), nullable=True))
    op.add_column("cohorts", sa.Column("lectures_with", sa.Integer(), nullable=True))
    op.add_column("groups", sa.Column("track", sa.String(length=8), nullable=True))
    op.add_column("elective_options", sa.Column("enrolled", sa.Integer(), nullable=True))
    op.add_column("components", sa.Column("auto_group", sa.JSON(), nullable=True))
    op.add_column("batches", sa.Column("is_auto", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column(
        "batches",
        sa.Column("chain_group", sa.String(length=60), nullable=False, server_default=""),
    )
    op.add_column(
        "solver_settings",
        sa.Column("tutorial_max", sa.Integer(), nullable=False, server_default="30"),
    )
    op.add_column(
        "solver_settings",
        sa.Column("cabin_max", sa.Integer(), nullable=False, server_default="15"),
    )
    op.add_column(
        "solver_settings",
        sa.Column("cabin_usual", sa.Integer(), nullable=False, server_default="12"),
    )
    op.add_column(
        "solver_settings",
        sa.Column("min_elective_size", sa.Integer(), nullable=False, server_default="20"),
    )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
