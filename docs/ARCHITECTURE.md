# How the pieces fit together

```
Browser (React single-page app)
      |  JSON over HTTP, this computer only
      v
backend/saarini/api/        routers: check input, call a service
      v
backend/saarini/services/   use cases: database, audit log, backups, solver jobs
      |              |                      |
      v              v                      v
    db/        domain/ and solver/         io/
  SQLite       pure Python rules       Excel, CSV, PDF
```

## Design choices

- **One program, one data folder.** FastAPI serves the built React app and the API. There is no
  database server or queue. The folder is `~/Library/Application Support/Saarini` on macOS and
  `%LOCALAPPDATA%\Saarini` on Windows; `SAARINI_DATA_DIR` overrides it.
- **A pure core.** `domain/` and `solver/` import neither FastAPI nor SQLAlchemy, so the rules can
  be tested without a database and the solver can run in its own process.
- **One source of truth for rules.** A single validator serves the grid, the warnings panel and the
  solver's final check, so what looks clean on screen is clean.
- **Local only.** The server binds to `127.0.0.1`. A guard rejects requests with a foreign `Host`,
  and changes coming from another site. There are no accounts, because only that computer can
  reach it.
- **Safe editing.** Editable records carry a revision number, so a stale change is refused rather
  than overwriting a newer one.
- **Backups first.** The database is backed up daily and before any schema change or large
  operation.

## Folders

| Folder | Holds |
|---|---|
| `backend/` | server, database, rules, solver, import and export, tests |
| `frontend/` | screens, components, unit and browser tests |
| `design/` | colour themes, fonts, logo |
| `packaging/` | Windows and macOS builds |
| `scripts/` | development runner, benchmarks, independent timetable audits |
