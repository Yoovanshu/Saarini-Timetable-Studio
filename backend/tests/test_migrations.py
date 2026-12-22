"""Migration safety: upgrading a 0001 database to head keeps every row, adds the M.Com columns
with their defaults, and the models agree with the migrations.

Covers: db/migrations/versions/0002_mcom_structures.py (hand-written; note the
batch-migration trap that cascade-deletes child rows).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import event

from saarini.db.migrate import alembic_config
from saarini.db.models import Base

# Parent -> child order, with the foreign-key columns each row needs.
ROWS: list[tuple[str, dict[str, str]]] = [
    ("terms", {}),
    ("programmes", {}),
    ("courses", {}),
    ("cohorts", {"term_id": "terms", "programme_id": "programmes"}),
    ("sections", {"cohort_id": "cohorts"}),
    ("group_sets", {"cohort_id": "cohorts"}),
    ("groups", {"group_set_id": "group_sets", "section_id": "sections"}),
    ("elective_options", {"cohort_id": "cohorts", "course_id": "courses"}),
    ("offerings", {"term_id": "terms", "course_id": "courses"}),
    ("components", {"offering_id": "offerings"}),
    ("batches", {"component_id": "components"}),
    ("sessions", {"term_id": "terms", "batch_id": "batches"}),
    ("versions", {"term_id": "terms"}),
    ("solver_settings", {"term_id": "terms"}),
]
NEW_COLUMNS = {
    "cohorts": {
        "tutorial_halls": [],
        "tutorial_cabin_allowed": 1,
        "track_rules": None,
        "lectures_with": None,
    },
    "groups": {"track": None},
    "elective_options": {"enrolled": None},
    "components": {"auto_group": None},
    "batches": {"is_auto": 0, "chain_group": ""},
    "solver_settings": {
        "tutorial_max": 30,
        "cabin_max": 15,
        "cabin_usual": 12,
        "min_elective_size": 20,
        # 0006: an existing term has the teacher run rules off
        "teacher_break_after": 0,
        "teacher_run_max": 0,
        "teacher_day_soft": 0,
    },
}


def _value(col: Any) -> Any:
    kind = str(col["type"]).upper()
    if "JSON" in kind:
        return "{}" if col["name"] in ("audience", "weights") else "[]"
    if "BOOL" in kind or "INT" in kind or "FLOAT" in kind:
        return 1 if "INT" in kind and col["name"] in ("start_month", "end_month") else 0
    if "DATETIME" in kind:
        return dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    if col["name"] == "status":
        return "draft"
    if col["name"] == "parity":
        return "odd"
    return col["name"][:6] + "x"


def _insert_rows(engine: sa.Engine) -> dict[str, int]:
    """One row in each table, filled from the schema itself. Returns table -> new id."""
    insp = sa.inspect(engine)
    ids: dict[str, int] = {}
    with engine.begin() as conn:
        for table, parents in ROWS:
            values: dict[str, Any] = {}
            for col in insp.get_columns(table):
                name = col["name"]
                if name in parents:
                    values[name] = ids[parents[name]]
                elif name == "id" or col["nullable"]:
                    continue
                else:
                    values[name] = _value(col)
            meta = sa.Table(table, sa.MetaData(), autoload_with=engine)
            key = conn.execute(sa.insert(meta).values(**values)).inserted_primary_key
            assert key is not None
            ids[table] = key[0]
    return ids


def _count(engine: sa.Engine, table: str) -> int:
    with engine.connect() as conn:
        return conn.execute(sa.text(f'SELECT COUNT(*) FROM "{table}"')).scalar_one()


def _upgrade(engine: sa.Engine, target: str) -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, target)


def _engine(tmp_path: Path) -> sa.Engine:
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")  # as the real engine does

    return engine


def test_upgrade_from_0001_keeps_every_row(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _upgrade(engine, "0001")
    ids = _insert_rows(engine)
    before = {table: _count(engine, table) for table, _ in ROWS}
    assert all(n == 1 for n in before.values())

    _upgrade(engine, "head")

    assert {table: _count(engine, table) for table, _ in ROWS} == before
    with engine.connect() as conn:
        # Links between parents and children survive.
        assert (
            conn.execute(
                sa.text(
                    "SELECT COUNT(*) FROM sessions s JOIN batches b ON b.id = s.batch_id "
                    "JOIN components c ON c.id = b.component_id "
                    "JOIN offerings o ON o.id = c.offering_id "
                    "JOIN cohorts k ON k.term_id = o.term_id "
                    "JOIN sections x ON x.cohort_id = k.id "
                    "JOIN groups g ON g.section_id = x.id"
                )
            ).scalar_one()
            == 1
        )
        for table, wanted in NEW_COLUMNS.items():
            row = (
                conn.execute(sa.text(f'SELECT * FROM "{table}" WHERE id = :i'), {"i": ids[table]})
                .mappings()
                .one()
            )
            for column, default in wanted.items():
                got = row[column]
                if isinstance(default, list):
                    assert got in ("[]", [])
                else:
                    assert got == default, (table, column, got)


def test_models_and_migrations_agree(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _upgrade(engine, "head")
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": False})
        assert compare_metadata(ctx, Base.metadata) == []


def test_0003_adds_the_levels_without_touching_edited_rows(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _upgrade(engine, "0002")
    stamp = "2026-01-01 00:00:00.000000"
    with engine.begin() as conn:
        for key, label, prio in (
            ("professor", "Professor", "highest"),
            ("guest_faculty", "Guest Faculty", "normal"),
            ("tutor", "Tutor", "high"),  # edited by the office: must stay
        ):
            conn.execute(
                sa.text(
                    "INSERT INTO lookups (rev, created_at, updated_at, kind, key, label, "
                    "sort_order, data, is_active) VALUES (1, :t, :t, 'designation', :k, :l, 0, "
                    ":d, 1)"
                ),
                {"t": stamp, "k": key, "l": label, "d": f'{{"priority": "{prio}"}}'},
            )
        for name, des, prio in (
            ("Demo Guest", "guest_faculty", "normal"),
            ("Demo Assistant", "assistant_professor", "normal"),
            ("Demo Tutor", "tutor", "high"),
        ):
            conn.execute(
                sa.text(
                    "INSERT INTO teachers (rev, created_at, updated_at, title, full_name, "
                    "display_name, short_name, designation, affiliation, email, phone, priority, "
                    "max_periods_week_strength, max_periods_day_strength, max_consecutive_strength, "
                    "max_days_week_strength, is_active, notes, is_demo) VALUES (1, :t, :t, '', :n, "
                    ":n, '', :d, 'department', '', '', :p, 'high', 'high', 'high', 'high', 1, '', 0)"
                ),
                {"t": stamp, "n": name, "d": des, "p": prio},
            )
    _upgrade(engine, "head")
    with engine.connect() as conn:
        lookups = dict(
            conn.execute(sa.text("SELECT key, json_extract(data, '$.priority') FROM lookups")).all()
        )
        teachers = dict(conn.execute(sa.text("SELECT full_name, priority FROM teachers")).all())
        important = conn.execute(sa.text("SELECT DISTINCT important FROM teachers")).all()
    assert lookups == {
        "senior_professor": "top",  # Level 1 is new
        "professor": "highest",
        "guest_faculty": "low",  # still at the old default: moved to Level 5
        "tutor": "high",  # the office had changed it: untouched
    }
    assert teachers == {"Demo Guest": "low", "Demo Assistant": "normal", "Demo Tutor": "high"}
    assert important == [(0,)]
