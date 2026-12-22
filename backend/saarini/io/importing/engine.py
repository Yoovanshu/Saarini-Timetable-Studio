"""Import engine: analyse rows (preview), then apply them (commit) and undo a committed import.

Depends on: io.importing.{columns,mapping,refs,specs}, domain.names, sqlalchemy.

Modes: "add" (new rows only), "upsert" (add and update by key), "replace" (also delete records
that are not in the file). Preview never writes; commit runs the same analysis first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.domain.names import find_similar
from saarini.io.importing.mapping import auto_map
from saarini.io.importing.refs import RefContext, norm
from saarini.io.importing.specs import Spec

MODES = ("add", "upsert", "replace")


@dataclass
class ImportRequest:
    headers: list[str]
    rows: list[list[str]]
    mapping: dict[int, str] | None = None
    mode: str = "upsert"
    resolutions: dict[str, dict[str, str]] = field(default_factory=dict)
    row_matches: dict[int, int] = field(default_factory=dict)  # row index -> existing id
    skip_errors: bool = False


@dataclass
class RowResult:
    index: int
    status: str  # new | update | unchanged | skip | error
    errors: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    match_id: int | None = None
    match_label: str = ""
    similar: list[dict[str, Any]] = field(default_factory=list)
    record: dict[str, Any] = field(default_factory=dict)
    reason: str = ""  # why an unreadable Student choices row is unreadable (counted, never shown)


@dataclass
class Analysis:
    mapping: dict[int, str]
    missing_columns: list[str]
    rows: list[RowResult]
    deletes: list[int]
    refs: RefContext

    def summary(self) -> dict[str, int]:
        out = {
            "new": 0,
            "update": 0,
            "unchanged": 0,
            "skip": 0,
            "error": 0,
            "delete": len(self.deletes),
        }
        for r in self.rows:
            out[r.status] += 1
        return out


def _keep_spelling(fields: dict[str, Any], row: Any) -> None:
    """A name or code that differs only in capitals or spacing keeps its existing spelling."""
    for k in ("name", "full_name", "code"):
        if (
            k in fields
            and fields[k]
            and norm(str(fields[k])) == norm(str(getattr(row, k, "") or ""))
        ):
            fields.pop(k)


def _keep_extra_hints(fields: dict[str, Any], row: Any) -> None:
    """A course's programme hints list every programme and semester it is taught to, but the
    Courses sheet shows only the first. Importing that same first hint again must not drop the
    others (they are what the Course plan draft is made from)."""
    new, old = fields.get("programme_hints"), getattr(row, "programme_hints", None)
    if new and old and old[0] == new[0]:
        fields.pop("programme_hints")


def _label(spec: Spec, row: Any) -> str:
    return getattr(row, "full_name", None) or getattr(row, "name", "") or str(row.id)


def analyse(
    session: Session, spec: Spec, req: ImportRequest, refs: RefContext | None = None
) -> Analysis:
    refs = refs or RefContext(session, resolutions=req.resolutions)
    mapping = req.mapping if req.mapping is not None else auto_map(req.headers, spec.columns)
    mapped = set(mapping.values())
    missing = [c.label for c in spec.columns if c.required and c.key not in mapped]
    existing_rows = list(session.scalars(select(spec.model)))
    by_id = {r.id: r for r in existing_rows}
    index: dict[str, Any] = {}
    for r in existing_rows:
        for k in spec.row_key(r):
            index.setdefault(k, r)
    seen_keys: dict[str, int] = {}
    matched_ids: set[int] = set()
    results: list[RowResult] = []
    for i, cells in enumerate(req.rows):
        if not any(c.strip() for c in cells):
            continue
        res = RowResult(index=i, status="new")
        rec: dict[str, Any] = {}
        for col_idx, key in mapping.items():
            col = spec.column(key)
            text = cells[col_idx] if col_idx < len(cells) else ""
            try:
                value = col.parse(text)
            except ValueError as exc:
                res.errors[key] = str(exc)
                continue
            if value in (None, "", []):
                if col.required:
                    res.errors[key] = "This is required."
                rec[key] = None if value in (None, "") else value
                continue
            if col.ref:
                values = value if isinstance(value, list) else [value]
                resolved = []
                for v in values:
                    got = refs.resolve(col.ref, v)
                    if got is None:
                        res.errors[key] = f"Choose what “{v}” means, or correct it."
                    resolved.append(got)
                if key not in res.errors:
                    value = resolved if isinstance(value, list) else resolved[0]
            rec[key] = value
        res.record = rec
        fields: dict[str, Any] = {}
        if missing:
            res.errors.setdefault("_", "Some required columns are not matched.")
        mkey = spec.match_key(rec) if not res.errors else None
        if mkey:
            if mkey in seen_keys:
                res.errors["_"] = f"This row repeats row {seen_keys[mkey] + 2}."
            seen_keys.setdefault(mkey, i)
        match = (
            by_id.get(req.row_matches[i])
            if i in req.row_matches
            else (index.get(mkey) if mkey else None)
        )
        if not res.errors:
            try:
                fields = spec.to_fields(rec, refs, session)
            except (ValueError, KeyError) as exc:
                res.errors["_"] = str(exc)
        if match is not None:
            _keep_spelling(fields, match)
            _keep_extra_hints(fields, match)
        if res.errors:
            res.status = "error"
        elif match is not None:
            res.match_id, res.match_label = match.id, _label(spec, match)
            matched_ids.add(match.id)
            if req.mode == "add":
                res.status = "skip"
            else:
                changed = any(getattr(match, k) != v for k, v in fields.items())
                res.status = "update" if changed else "unchanged"
        elif spec.warn_similar is not None and rec.get("full_name"):
            sims = find_similar(
                rec["full_name"], spec.warn_similar(rec, session), person=True, threshold=90
            )
            if sims:
                res.similar = [{"id": m.id, "label": m.label, "score": m.score} for m in sims]
                res.warnings.append(f"Looks like {sims[0].label}, who is already listed.")
        results.append(res)
    deletes = []
    if req.mode == "replace" and spec.allow_replace:
        deletes = [r.id for r in existing_rows if r.id not in matched_ids]
    return Analysis(mapping, missing, results, deletes, refs)


def _snapshot(row: Any) -> dict[str, Any]:
    out = {}
    for col in row.__table__.columns:
        if col.key in ("created_at", "updated_at"):
            continue
        out[col.key] = getattr(row, col.key)
    return out


class ImportBlocked(Exception):
    """Commit refused: rows still have errors (and skip_errors is off) or columns are missing."""


def commit(
    session: Session, spec: Spec, req: ImportRequest, actor_id: int | None
) -> tuple[dict[str, int], dict[str, Any]]:
    """Apply the import. Returns (summary, undo data). The caller backs up first and commits."""
    if req.mode not in MODES:
        raise ImportBlocked("Choose how to import: add only, add and update, or replace all.")
    refs = RefContext(session, resolutions=req.resolutions)
    first = analyse(session, spec, req, refs)
    if first.missing_columns:
        raise ImportBlocked(
            "Match these required columns first: " + ", ".join(first.missing_columns)
        )
    if any(r.status == "error" for r in first.rows) and not req.skip_errors:
        raise ImportBlocked("Some rows have problems. Fix them, or choose to skip them.")
    created_refs = refs.create_pending(actor_id)
    refs.preview = False
    undo: dict[str, Any] = {
        "table": spec.model.__tablename__,
        "created": [],
        "updated": [],
        "deleted": [],
        "refs_created": created_refs,
    }
    by_id = {r.id: r for r in session.scalars(select(spec.model))}
    for res in first.rows:
        if res.status not in ("new", "update"):
            continue
        fields = spec.to_fields(res.record, refs, session)
        if res.status == "new":
            if spec.entity == "programmes" and "colour" not in fields:
                from saarini.api.programmes import next_colour

                fields["colour"] = next_colour(session)
            row = spec.model(**fields, updated_by=actor_id)
            session.add(row)
            session.flush()
            undo["created"].append(row.id)
        else:
            row = by_id[res.match_id]
            _keep_spelling(fields, row)
            _keep_extra_hints(fields, row)
            before = {k: getattr(row, k) for k in fields}
            for k, v in fields.items():
                setattr(row, k, v)
            row.updated_by = actor_id
            undo["updated"].append({"id": row.id, "before": before})
    for row_id in first.deletes:
        row = by_id[row_id]
        undo["deleted"].append(_snapshot(row))
        session.delete(row)
    session.flush()
    return first.summary(), _jsonable(undo)


def _jsonable(v: Any) -> Any:
    from datetime import datetime

    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def undo_import(
    session: Session, model: Any, undo: dict[str, Any], lookup_tables: dict[str, Any]
) -> None:
    """Reverse a committed import using its undo data."""
    from datetime import datetime

    for row_id in undo.get("created", []):
        row = session.get(model, row_id)
        if row is not None:
            session.delete(row)
    for item in undo.get("updated", []):
        row = session.get(model, item["id"])
        if row is not None:
            for k, v in item["before"].items():
                setattr(row, k, v)
    session.flush()
    for data in undo.get("deleted", []):
        clean = {
            k: (datetime.fromisoformat(v) if isinstance(v, str) and k.endswith("_at") and v else v)
            for k, v in data.items()
        }
        session.add(model(**clean))
    session.flush()
    for ref in reversed(undo.get("refs_created", [])):
        row = session.get(lookup_tables[ref["table"]], ref["id"])
        if row is not None:
            session.delete(row)
