"""Command line: the student-groups Excel file for a saved timetable and a student sheet.

Usage (from backend/):
  uv run python ../scripts/student_groups.py --db <BACKUP of saarini.db> --version <id> \
      --sheet <students.xlsx|csv> [--class "<class name>"] --out <groups.xlsx>

Give it a BACKUP copy of the database (one from the app's own backups folder), not a plain copy of
the file while the app is running: a running database keeps its newest changes in a separate
"-wal" file that a plain copy leaves behind, so the copy can be out of date. The database is read
into memory (opened read-only and "immutable") and the file is never written, so nothing (no
"-wal" or "-shm" file) is created beside it. Prints counts only (never a name or roll number). The
output file holds student names: keep it private. Depends on: saarini.services.student_groups,
saarini.io.student_groups_xlsx.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from saarini.db.models import Cohort, Version
from saarini.io.student_groups_xlsx import to_xlsx
from saarini.services import student_groups as svc


def open_readonly(path: Path) -> Session:
    """The database file read into memory. `mode=ro` alone still makes -shm/-wal files beside a
    database in write-ahead mode; `immutable=1` makes SQLite touch nothing but read the file, and
    the in-memory copy is then the only thing the session sees."""
    uri = f"file:{quote(str(path.resolve()))}?mode=ro&immutable=1"
    source = sqlite3.connect(uri, uri=True)
    memory = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        source.backup(memory)
    finally:
        source.close()
    engine = create_engine("sqlite://", creator=lambda: memory)
    session = Session(engine)
    session.connection().exec_driver_sql("PRAGMA query_only=ON")
    return session


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--db", required=True, type=Path, help="a BACKUP copy of saarini.db")
    ap.add_argument("--version", required=True, type=int, help="the timetable (version) id")
    ap.add_argument("--sheet", required=True, type=Path, help="the student sheet (.xlsx or .csv)")
    ap.add_argument(
        "--class",
        dest="cls",
        default="",
        help="the class name, if the sheet has no Programme and Semester columns",
    )
    ap.add_argument("--out", required=True, type=Path, help="the Excel file to write")
    args = ap.parse_args(argv)
    if not args.db.is_file() or not args.sheet.is_file():
        print("The database copy or the sheet was not found.", file=sys.stderr)
        return 2
    wal = args.db.with_name(args.db.name + "-wal")
    if wal.is_file() and wal.stat().st_size > 0:
        print(
            "Warning: this database has a -wal file beside it, so it was copied (or is still "
            "used) while the app was running and the newest changes may be missing. Use a backup "
            "from the app's backups folder.",
            file=sys.stderr,
        )
    with open_readonly(args.db) as session:
        version = session.get(Version, args.version)
        if version is None:
            print("That timetable (version) is not in this database.", file=sys.stderr)
            return 2
        class_id = None
        if args.cls:
            rows = session.scalars(select(Cohort).where(Cohort.term_id == version.term_id))
            hit = [c for c in rows if c.display_name.strip().lower() == args.cls.strip().lower()]
            if not hit:
                print("No class with that name in this timetable's term.", file=sys.stderr)
                return 2
            class_id = hit[0].id
        try:
            sheet = svc.read_sheet(args.sheet.name, args.sheet.read_bytes())
            report = svc.generate(session, args.version, sheet, class_id)
        except svc.StudentGroupsError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        from saarini.db.models import SolverSettings

        st = session.scalar(select(SolverSettings).where(SolverSettings.term_id == version.term_id))
        args.out.write_bytes(to_xlsx(report, version.name, st.tutorial_max if st else 30))
    for key, value in report.summary.items():
        print(f"{key}: {value}")
    print("Wrote the Excel file. It holds student names: keep it private.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
