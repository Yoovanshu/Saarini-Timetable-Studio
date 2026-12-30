<p align="center"><img src="design/logo/saarini-icon-1024.png" width="96" alt="Saarini logo"></p>

# Saarini: Timetable Studio

Saarini (from *samay-saarini*, Hindi for "timetable") builds clash-free weekly timetables for a
university department. You enter halls, teachers, courses and classes, a constraint solver places
every class, you adjust the result by drag and drop, and you print it as Excel or PDF.

It runs entirely on one computer: no server to host, no account, no internet. It was built around
the needs of a commerce department at the University of Delhi, where several programmes share a few
halls, students choose electives in many combinations and practical groups run in parallel.

![The timetable workspace](docs/screens/14-timetable.png)

All names and data in the screenshots are made up.

## What it does

- **Exact clash checking.** Students are modelled as the smallest groups who always sit together,
  so clashes between elective combinations and practical groups are found precisely.
- **Automatic generation** with Google OR-Tools CP-SAT: teacher availability and limits, hall seats
  and equipment, lunch breaks, double periods, fixed times and your own rules.
- **Fine-tuning by hand** with drag and drop, live clash colouring, locks, undo and redo.
- **Publishing and comparing** versions, so an old printout stays correct.
- **Import and export** in Excel and CSV, with preview and undo. Timetables print by hall, class or
  teacher.
- **Term to term reuse**, automatic backups and reports on teacher workload and hall use.

| Classes and students | One class's week | Export |
|---|---|---|
| ![Classes](docs/screens/10-classes.png) | ![Class timetable](docs/screens/15-timetable-class.png) | ![Export](docs/screens/16-export.png) |

## Run it

You need [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/) 24. Python 3.12 or
newer is fetched by uv if you do not have it.

```bash
git clone https://github.com/Yoovanshu/Saarini-Timetable-Studio.git
```

```bash
cd Saarini-Timetable-Studio
```

```bash
(cd frontend && npm ci && npm run build)
```

```bash
(cd backend && uv run saarini serve)
```

Then open <http://127.0.0.1:8765>. The first start walks you through setup, and offers made-up demo
data so you can try everything.

For development with live reload, run `python3 scripts/dev.py` and open <http://localhost:5173>.
It keeps its data in a separate `.devdata/` folder.

## Test it

```bash
(cd backend && uv run pytest)
```

```bash
(cd frontend && npm test)
```

Browser tests are in `frontend/tests/e2e` (Playwright, `npm run e2e`).

## Built with

| Part | Tools |
|---|---|
| Solver | Google OR-Tools CP-SAT, with a guided large-neighbourhood search |
| Server | Python, FastAPI, SQLAlchemy, Alembic, SQLite |
| Interface | React, TypeScript, Vite, Tailwind CSS, TanStack Query |
| Exports | ReportLab (PDF), openpyxl (Excel) |
| Packaging | PyInstaller for Windows and macOS |

## Learn more

- [How the pieces fit together](docs/ARCHITECTURE.md)
- [How a timetable is made](docs/SCHEDULING.md)

Fonts carry their own licences, in `design/fonts/licenses`.
