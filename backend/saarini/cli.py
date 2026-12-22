"""Command line: `saarini serve | selftest | bench | synth | seed-demo | backup | diagnostics`.

Depends on: config, main, solver.selftest.
"""

from __future__ import annotations

import argparse
import json
import sys

from saarini.config import DEFAULT_PORT, AppConfig


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from saarini.main import create_app

    config = AppConfig(port=args.port)
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="info")
    return 0


def _selftest(_: argparse.Namespace) -> int:
    from saarini.solver.selftest import run_selftest

    result = run_selftest()
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


def _bench(args: argparse.Namespace) -> int:
    from saarini.solver.bench import main

    return main(args.scale, args.budget, args.seed, args.workers)


def _synth(args: argparse.Namespace) -> int:
    from pathlib import Path

    from saarini.services.synth import workbook_bytes

    data = workbook_bytes(args.scale, args.seed)
    out = Path(args.out or f"saarini-synth-{args.scale}-{args.seed}.xlsx")
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data) // 1024} KB)")
    if args.seed_db:
        return _seed(args.scale, args.seed, demo=False)
    return 0


def _seed(scale: str, seed: int, demo: bool) -> int:
    from sqlalchemy import select

    from saarini.db.engine import Database
    from saarini.db.models import Term, TimeTemplate
    from saarini.domain.terms import suggest_term
    from saarini.domain.timegrid import default_period_dicts
    from saarini.services import demo as demo_service
    from saarini.services.startup import prepare_database
    from saarini.services.synth import workbook_bytes

    config = AppConfig()
    config.ensure_dirs()
    db = Database(config.db_path)
    prepare_database(config, db)
    with db.session() as s:
        term = s.scalar(select(Term).order_by(Term.id.desc()).limit(1))
        if term is None:
            from datetime import date

            sug = suggest_term(date.today())
            term = Term(
                name=sug.name,
                parity=sug.parity,
                start_month=sug.start_month,
                start_year=sug.start_year,
                end_month=sug.end_month,
                end_year=sug.end_year,
            )
            s.add(term)
            s.flush()
            s.add(TimeTemplate(term_id=term.id, periods=default_period_dicts()))
            s.flush()
        if demo:
            demo_service.load_demo(s, term.id, scale, None)
        else:
            from saarini.io.workbook import import_workbook

            import_workbook(
                s, workbook_bytes(scale, seed), "synth.xlsx", term.id, None, skip_errors=True
            )
        print(f"Seeded {scale} data into term '{term.name}' in {config.data_dir}")
    db.dispose()
    return 0


def _backup(_: argparse.Namespace) -> int:
    from saarini.services import backups

    config = AppConfig()
    if not config.db_path.exists():
        print(f"No Saarini data found in {config.data_dir}.")
        return 1
    path = backups.create_backup(config.db_path, config.backups_dir, "manual")
    print(f"Backup saved: {path}")
    return 0


def _diagnostics(args: argparse.Namespace) -> int:
    from pathlib import Path

    from saarini.services import diagnostics

    config = AppConfig()
    out = Path(args.out or "saarini-diagnostics.zip")
    out.write_bytes(diagnostics.build_zip(config))
    print(f"Diagnostics saved: {out.resolve()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="saarini", description="Saarini: Timetable Studio")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the web server")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.set_defaults(func=_serve)
    selftest = sub.add_parser("selftest", help="check that the solver runs")
    selftest.set_defaults(func=_selftest)
    bench = sub.add_parser("bench", help="solve a synthetic term and report speed and quality")
    bench.add_argument(
        "--scale", default="dept", choices=["tiny", "small", "dept", "tight", "mcom"]
    )
    bench.add_argument("--budget", type=float, default=30.0, help="seconds")
    bench.add_argument("--seed", type=int, default=1)
    bench.add_argument("--workers", type=int, default=8)
    bench.set_defaults(func=_bench)
    synth = sub.add_parser(
        "synth", help="write a synthetic setup workbook (and optionally load it)"
    )
    synth.add_argument(
        "--scale", choices=["tiny", "small", "dept", "tight", "mcom"], default="dept"
    )
    synth.add_argument("--seed", type=int, default=42)
    synth.add_argument("--out", default="")
    synth.add_argument("--seed-db", action="store_true", help="also import it into the newest term")
    synth.set_defaults(func=_synth)
    seed_demo = sub.add_parser("seed-demo", help="load removable demo data into the newest term")
    seed_demo.add_argument("--scale", choices=["tiny", "small", "dept", "mcom"], default="small")
    seed_demo.set_defaults(func=lambda a: _seed(a.scale, 42, demo=True))
    sub.add_parser("backup", help="make a backup now").set_defaults(func=_backup)
    diag = sub.add_parser("diagnostics", help="write a small zip of technical details for support")
    diag.add_argument("--out", default="")
    diag.set_defaults(func=_diagnostics)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
