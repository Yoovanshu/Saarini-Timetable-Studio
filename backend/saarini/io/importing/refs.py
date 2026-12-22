"""Resolve text references in imported rows (a building name, a designation, a programme code,
a teacher name) to existing records, suggest close matches, or create new ones on commit.

Depends on: sqlalchemy, db.models, domain.names.

Reference kinds:
  building              by name; can be created
  lookup:<kind>         by key or label; can be created (not size_class)
  programme             by code or name; can be created (code = name given)
  teacher, hall         by name; cannot be created here (import them first)
Resolutions from the user: {kind: {raw value: "create" | "<id or key>"}}.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saarini.db.models import Building, Hall, Lookup, Programme, Teacher
from saarini.domain.names import person_similarity, text_similarity, tokens

CREATABLE = (
    "building",
    "programme",
    "lookup:designation",
    "lookup:course_type",
    "lookup:hall_feature",
    "lookup:title",
    "lookup:component_type",
)


def norm(v: str) -> str:
    return re.sub(r"\s+", " ", v.strip().lower())


@dataclass
class Unknown:
    kind: str
    value: str
    suggestions: list[dict[str, Any]]
    creatable: bool
    resolution: str  # "create", an id/key, or "" when it still needs a decision


@dataclass
class RefContext:
    session: Session
    resolutions: dict[str, dict[str, str]] = field(default_factory=dict)
    _index: dict[str, dict[str, str]] = field(default_factory=dict)  # kind -> norm value -> id/key
    _labels: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # kind -> [(id, label)]
    unknown: dict[tuple[str, str], Unknown] = field(default_factory=dict)
    preview: bool = True  # while previewing, references to be created are placeholders

    def _load(self, kind: str) -> None:
        if kind in self._index:
            return
        idx: dict[str, str] = {}
        labels: list[tuple[str, str]] = []
        s = self.session
        if kind == "building":
            for b in s.scalars(select(Building)):
                idx[norm(b.name)] = str(b.id)
                if b.code:
                    idx.setdefault(norm(b.code), str(b.id))
                labels.append((str(b.id), b.name))
        elif kind == "programme":
            for p in s.scalars(select(Programme)):
                idx[norm(p.code)] = str(p.id)
                idx.setdefault(norm(p.name), str(p.id))
                labels.append((str(p.id), f"{p.code} ({p.name})"))
        elif kind == "teacher":
            for t in s.scalars(select(Teacher)):
                idx[" ".join(tokens(t.full_name))] = str(t.id)
                idx.setdefault(norm(t.display_name), str(t.id))
                if t.short_name:
                    idx.setdefault(norm(t.short_name), str(t.id))
                labels.append((str(t.id), t.full_name))
        elif kind == "hall":
            for h in s.scalars(select(Hall)):
                idx[norm(h.name)] = str(h.id)
                if h.code:
                    idx.setdefault(norm(h.code), str(h.id))
                labels.append((str(h.id), h.name))
        elif kind.startswith("lookup:"):
            lk = kind.split(":", 1)[1]
            for row in s.scalars(select(Lookup).where(Lookup.kind == lk)):
                idx[norm(row.key)] = row.key
                idx.setdefault(norm(row.label), row.key)
                labels.append((row.key, row.label))
        self._index[kind] = idx
        self._labels[kind] = labels

    def _lookup_key(self, kind: str, value: str) -> str:
        return " ".join(tokens(value)) if kind == "teacher" else norm(value)

    def resolve(self, kind: str, value: str) -> str | None:
        """Return the id/key, "create:<value>" when it will be created, or None if unresolved."""
        self._load(kind)
        found = self._index[kind].get(self._lookup_key(kind, value))
        if found is not None:
            return found
        chosen = self.resolutions.get(kind, {}).get(value, "")
        creatable = kind in CREATABLE
        if not chosen and creatable:
            chosen = "create"
        key = (kind, value)
        if key not in self.unknown:
            score = person_similarity if kind == "teacher" else text_similarity
            sugg = sorted(
                (
                    {"id": i, "label": label, "score": score(value, label)}
                    for i, label in self._labels[kind]
                ),
                key=lambda d: -d["score"],
            )
            self.unknown[key] = Unknown(
                kind, value, [d for d in sugg if d["score"] >= 60][:5], creatable, chosen
            )
        if chosen == "create":
            return f"create:{value}" if creatable else None
        if chosen and any(chosen == i for i, _ in self._labels[kind]):
            return chosen
        return None

    # --- commit-time creation -------------------------------------------------------------
    def create_pending(self, actor_id: int | None) -> list[dict[str, Any]]:
        """Create every reference resolved as 'create'. Returns [{table, id}] for undo."""
        created: list[dict[str, Any]] = []
        for (kind, value), u in self.unknown.items():
            if u.resolution != "create" or not u.creatable:
                continue
            s = self.session
            if kind == "building":
                order = (s.scalar(select(func.max(Building.sort_order))) or 0) + 1
                row: Any = Building(name=value.strip(), sort_order=order, updated_by=actor_id)
                s.add(row)
                s.flush()
                self._index[kind][norm(value)] = str(row.id)
                created.append({"table": "buildings", "id": row.id})
            elif kind == "programme":
                from saarini.api.programmes import next_colour

                row = Programme(
                    name=value.strip(),
                    code=value.strip()[:32],
                    colour=next_colour(s),
                    updated_by=actor_id,
                )
                s.add(row)
                s.flush()
                self._index[kind][norm(value)] = str(row.id)
                created.append({"table": "programmes", "id": row.id})
            elif kind.startswith("lookup:"):
                lk = kind.split(":", 1)[1]
                key = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")[:64] or "item"
                existing = s.scalar(select(Lookup).where(Lookup.kind == lk, Lookup.key == key))
                if existing is None:
                    order = (
                        s.scalar(select(func.max(Lookup.sort_order)).where(Lookup.kind == lk)) or 0
                    ) + 1
                    row = Lookup(
                        kind=lk,
                        key=key,
                        label=value.strip(),
                        sort_order=order,
                        data={},
                        updated_by=actor_id,
                    )
                    s.add(row)
                    s.flush()
                    created.append({"table": "lookups", "id": row.id})
                self._index[kind][norm(value)] = key
        return created

    def final(self, kind: str, resolved: str) -> str:
        """Turn 'create:<value>' into the id/key created on commit."""
        if resolved.startswith("create:"):
            value = resolved[len("create:") :]
            if self.preview:
                return (
                    re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
                    if kind.startswith("lookup:")
                    else "0"
                )
            return self._index[kind][norm(value)]
        return resolved
