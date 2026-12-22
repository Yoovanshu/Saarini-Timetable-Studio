"""audit_core: shared report object and context for the independent timetable audit.

The audit never imports the `saarini` package.  It reads only the files it is given:
a database COPY, the exported Excel and PDF files, the student-group workbooks, the
official timetables and the syllabus CSV.  No real name or number is written in this code.
"""

from __future__ import annotations

import csv
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

SEV_ORDER = {"WRONG": 0, "BAD": 1, "NOTE": 2}
DAYN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class Report:
    """Collects findings (what is wrong) and the PASS/FAIL table (one row per check)."""

    def __init__(self):
        self.findings = []  # dict(sev, check, term, what, where, repro, conf)
        self.table = []  # dict(check, name, term, status, note)
        self.facts = []  # plain facts (numbers) printed in an appendix
        self.unverified = []

    def finding(self, check, sev, what, where="", repro="", conf="high", term=""):
        self.findings.append(
            dict(check=check, sev=sev, term=term, what=what, where=where, repro=repro, conf=conf)
        )

    def row(self, check, name, status, note="", term=""):
        self.table.append(dict(check=check, name=name, term=term, status=status, note=note))

    def fact(self, text):
        self.facts.append(text)

    def cannot(self, text):
        self.unverified.append(text)

    def status_for(self, check, term=""):
        """FAIL if a WRONG/BAD finding of this check exists for the term, else PASS."""
        bad = [
            f
            for f in self.findings
            if f["check"] == check and f["term"] == term and f["sev"] in ("WRONG", "BAD")
        ]
        return "FAIL" if bad else "PASS"

    def render(self) -> str:
        out = []
        out.append("# Independent timetable audit\n")
        fl = sorted(self.findings, key=lambda f: (SEV_ORDER[f["sev"]], f["check"], f["term"]))
        out.append(
            f"## Findings ({len(fl)}): WRONG {sum(1 for f in fl if f['sev'] == 'WRONG')}, "
            f"BAD {sum(1 for f in fl if f['sev'] == 'BAD')}, NOTE {sum(1 for f in fl if f['sev'] == 'NOTE')}\n"
        )
        for i, f in enumerate(fl, 1):
            out.append(
                f"{i}. **[{f['sev']}] {f['check']}{' / ' + f['term'] if f['term'] else ''}** {f['what']}"
            )
            if f["where"]:
                out.append(f"   - where: {f['where']}")
            if f["repro"]:
                out.append(f"   - how to reproduce: {f['repro']}")
            out.append(f"   - confidence: {f['conf']}")
        out.append("\n## Check table\n")
        out.append("| Check | Term | What | Result | Note |")
        out.append("|---|---|---|---|---|")
        for r in self.table:
            out.append(
                f"| {r['check']} | {r['term']} | {r['name']} | {r['status']} | {r['note']} |"
            )
        tt = getattr(self, "tables_text", "")
        if tt:
            out.append("\n## H: official periods vs ours, class by class (odd term)\n" + tt)
        if self.facts:
            out.append("\n## Facts (counts only)\n")
            out.extend(f"- {t}" for t in self.facts)
        if self.unverified:
            out.append("\n## Could not verify\n")
            out.extend(f"- {t}" for t in self.unverified)
        return "\n".join(out) + "\n"


@dataclass
class Ctx:
    term: str  # "odd" | "even"
    tt: object  # audit_db.Timetable
    facts: list  # audit_xlsx facts
    xinfo: dict
    pdf_pages: dict  # page -> list of lines (audit_pdf.read_lines)
    students: list | None
    student_path: str | None
    official_dir: str
    syllabus: dict  # code -> row
    args: object
    xlsx_path: str = ""
    pdf_path: str = ""

    def hall_name(self, hid):
        return self.tt.halls[hid]["name"] if hid else "(no hall)"

    def tname(self, tid):
        t = self.tt.teachers[tid]
        return t["display_name"] or (t["title"] + " " + t["full_name"]).strip()

    def tshort(self, tid):
        """The teacher's short name (what the timetable prints in tight places), else the display name."""
        t = self.tt.teachers[tid]
        return t.get("short_name") or self.tname(tid)

    def tnames(self, ids):
        return ", ".join(self.tname(i) for i in ids) or "TBA"

    def cls_name(self, cid):
        return self.tt.cohorts[cid]["display_name"]

    def describe(self, s):
        """Short anonymous description of a session: class, course, kind, batch, day/period, hall."""
        cl = "+".join(self.cls_name(c) for c in s.cohort_ids)
        where = (
            f"{DAYN[s.day]} P{s.start}" + (f"-P{s.start + s.dur - 1}" if s.dur > 1 else "")
            if s.day is not None
            else "unplaced"
        )
        return f"{cl} {s.code} {s.kind} '{s.batch_name}' {where} {self.hall_name(s.hall)}"


def read_syllabus(path):
    rows = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows[r["code"]] = r
    return rows


def label_tokens(label: str):
    return [p.strip() for p in label.split(",") if p.strip()]


def nl(label: str) -> str:
    """Drop the 'Elective X1' token that only the class view prints."""
    return ", ".join(p for p in label.split(", ") if not re.match(r"^Elective \w+$", p))
