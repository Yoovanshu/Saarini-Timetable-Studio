"""Five teacher levels, an Important flag, M.Com course order, tutorial priority, activity halls.

Written by hand on purpose (like 0002): op.add_column with plain string defaults only, because a
batch operation with an expression default rebuilds the table and foreign keys then cascade-delete
child rows. The data steps only touch rows still at the old defaults, and run safely twice.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "teachers", sa.Column("important", sa.Boolean(), nullable=False, server_default="0")
    )
    op.add_column(
        "programmes", sa.Column("rank_courses", sa.Boolean(), nullable=False, server_default="0")
    )
    op.add_column("halls", sa.Column("keep_free", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column(
        "solver_settings",
        sa.Column("tutorial_priority", sa.Integer(), nullable=False, server_default="3"),
    )
    op.add_column(
        "solver_settings",
        sa.Column("rank_teachers", sa.Boolean(), nullable=False, server_default="1"),
    )
    op.add_column("solver_settings", sa.Column("activity_from", sa.Integer(), nullable=True))

    # Level 1 (top) is new; guest faculty and tutors are Level 5 (low). Only rows that still
    # have the old default ("normal") change, so anything the office edited stays as it is.
    bind = op.get_bind()
    has_list = bind.execute(
        sa.text("SELECT 1 FROM lookups WHERE kind = 'designation' LIMIT 1")
    ).first()
    if has_list is not None:
        have = bind.execute(
            sa.text("SELECT 1 FROM lookups WHERE kind = 'designation' AND key = 'senior_professor'")
        ).first()
        if have is None:
            bind.execute(
                sa.text(
                    "INSERT INTO lookups (rev, created_at, updated_at, kind, key, label, "
                    "sort_order, data, is_active) VALUES (1, strftime('%Y-%m-%d %H:%M:%f','now'), "
                    "strftime('%Y-%m-%d %H:%M:%f','now'), 'designation', 'senior_professor', "
                    "'Senior Professor', -1, :data, 1)"
                ),
                {"data": '{"priority": "top", "weekly_load": null}'},
            )
        bind.execute(
            sa.text(
                "UPDATE lookups SET data = json_set(data, '$.priority', 'low') "
                "WHERE kind = 'designation' AND key IN ('guest_faculty', 'tutor') "
                "AND json_extract(data, '$.priority') = 'normal'"
            )
        )
    bind.execute(
        sa.text(
            "UPDATE teachers SET priority = 'low' WHERE priority = 'normal' "
            "AND designation IN ('guest_faculty', 'tutor')"
        )
    )


def downgrade() -> None:
    # Migrations are additive-only since 1.0.0; a released app never goes back.
    raise NotImplementedError("Restore a backup instead.")
