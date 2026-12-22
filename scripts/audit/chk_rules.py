"""chk_rules: checks E (teachers and halls), F (MBA rules) and the G list of suspicions that are about sessions.

Everything is rebuilt from the database copy (sessions, placements, availability, rules); the app's own
validator is not used.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

import audit_db as A
from audit_core import DAYN, Ctx, Report


def lunch_boundaries(tt):
    """Pairs (p, p+1) separated by at least 20 minutes: the lunch break (hard boundary)."""
    out = set()
    for i in range(len(tt.periods) - 1):
        a, b = tt.periods[i], tt.periods[i + 1]
        gap = (int(b["start"][:2]) * 60 + int(b["start"][3:])) - (
            int(a["end"][:2]) * 60 + int(a["end"][3:])
        )
        if gap >= 20:
            out.add(a["index"])
    return out


def runs_of(periods, lunch):
    """Split a sorted list of periods into runs; a lunch boundary ends a run."""
    runs = []
    cur = []
    for p in sorted(set(periods)):
        if cur and (p == cur[-1] + 1 and cur[-1] not in lunch):
            cur.append(p)
        else:
            if cur:
                runs.append(cur)
            cur = [p]
    if cur:
        runs.append(cur)
    return runs


def run(c: Ctx, rep: Report):
    tt, T = c.tt, c.term
    placed = [s for s in tt.sessions if s.day is not None]
    lunch = lunch_boundaries(tt)
    # ---------------- E1: teacher loads
    byt = defaultdict(lambda: defaultdict(set))
    for s in placed:
        for t in s.teachers:
            for d, p in s.periods:
                byt[t][d].add(p)
    run3 = run5plus = run_over4 = day_over5 = 0
    over5 = []
    long_runs = []
    for t, days in byt.items():
        for d, ps in days.items():
            rs = runs_of(ps, lunch)
            run3 += sum(1 for r in rs if len(r) >= 3)
            for r in rs:
                if len(r) > 4:
                    run_over4 += 1
                    long_runs.append((t, d, r))
            if len(ps) > 5:
                day_over5 += 1
                over5.append((t, d, len(ps)))
    for t, d, r in long_runs[:10]:
        rep.finding(
            "E1",
            "WRONG",
            f"{c.tname(t)} teaches {len(r)} periods in a row on {DAYN[d]} (P{r[0]}-P{r[-1]}); limit 4 without lunch",
            term=T,
        )
    for t, d, n in over5[:10]:
        rep.finding(
            "E1", "BAD", f"{c.tname(t)} teaches {n} periods on {DAYN[d]} (more than 5)", term=T
        )
    rep.row(
        "E1",
        "teacher load: no run over 4 (lunch splits runs), no more than 5 periods a day",
        "FAIL" if (run_over4 or day_over5) else "PASS",
        f"runs of 3+: {run3}; runs over 4: {run_over4}; teacher-days over 5: {day_over5}; {len(byt)} teachers",
        T,
    )
    # ---------------- E2: wishes
    tot_pl = tot_in = 0
    off = {}
    notgrid = []
    for t, days in byt.items():
        g = tt.avail.get(("teacher", t))
        if not g:
            notgrid.append(t)
            continue
        n = inn = 0
        for d, ps in days.items():
            for p in ps:
                n += 1
                if g.get(str(d), {}).get(str(p)) == "preferred":
                    inn += 1
        tot_pl += n
        tot_in += inn
        if inn < n:
            off[t] = (n, inn)
    top_off = [(t, v) for t, v in off.items() if A.is_senior(tt.teachers[t])]
    for t, (n, inn) in sorted(top_off, key=lambda x: x[1][1] - x[1][0])[:12]:
        rep.finding(
            "E2",
            "BAD",
            f"{c.tname(t)} ({tt.teachers[t]['priority']}) has {n - inn} of {n} teaching periods outside their preferred slots",
            term=T,
            repro="availability grid of the teacher vs placed periods",
        )
    rep.row(
        "E2",
        "teachers' wishes: periods inside preferred slots (all teachers with a wish grid)",
        "NOTE" if off else "PASS",
        f"{tot_in}/{tot_pl} periods inside wishes ({100 * tot_in / max(1, tot_pl):.1f}%); {len(off)} of {len(byt)} teachers have some period outside; senior/top-priority with periods outside: {len(top_off)}; "
        f"teachers placed with no wish grid: {[c.tname(t) for t in notgrid]}",
        T,
    )
    rep.fact(
        f"{T}: periods outside the teacher's own wishes (teacher: outside/placed): "
        + ", ".join(
            f"{c.tname(t)}: {n - i}/{n}"
            for t, (n, i) in sorted(off.items(), key=lambda kv: -(kv[1][0] - kv[1][1]))
        )
    )
    tut_ids = [t for t, v in tt.teachers.items() if v["designation"] in ("tutor", "guest_faculty")]
    tut_off = {t: off[t] for t in tut_ids if t in off}
    rep.fact(
        f"{T}: tutors with wishes: {len([t for t in tut_ids if ('teacher', t) in tt.avail])}/{len(tut_ids)}; tutors placed {len([t for t in tut_ids if t in byt])}; tutors with periods outside wishes: "
        f"{len(tut_off)} ({sum(v[0] - v[1] for v in tut_off.values())} periods)"
    )
    # ---------------- E3: Pragya ticks vs official PG sheet
    ticked = [t for t, v in tt.teachers.items() if v["can_use_reserved_halls"]]
    import audit_pdf as P
    import os

    pg_path = None
    for fn in os.listdir(c.official_dir):
        if "ONE YEAR" in fn.upper() or "ONE-YEAR" in fn.upper() or "PG" in fn.upper().split():
            pg_path = os.path.join(c.official_dir, fn)
    named = set()
    if pg_path and pg_path.endswith(".pdf"):
        pages = P.read_lines(pg_path)
        txt = re.sub(r"[^A-Z]", "", " ".join(l["text"] for p in pages.values() for l in p).upper())
        # teachers named in the one-year sheet (Pragya cells); the signature block lines are removed
        txt = txt[: txt.find("CONVENER") - 30] if "CONVENER" in txt else txt
        for t, v in tt.teachers.items():
            key = re.sub(r"[^A-Z]", "", v["full_name"].upper())
            first = re.sub(r"[^A-Z]", "", v["full_name"].upper().split()[0])
            if key in txt or (
                len(first) >= 5 and v["designation"] in ("tutor", "guest_faculty") and first in txt
            ):
                named.add(t)
        extra = [t for t in ticked if t not in named]
        missing = [t for t in named if t not in ticked]
        rep.fact(
            f"{T}: teachers ticked for Pragya Bhawan {len(ticked)}; named in the official one-year PG sheet {len(named)}; ticked but not named there: {[c.tname(t) for t in extra]}; named there but not ticked: {[c.tname(t) for t in missing]}"
        )
        if extra or missing:
            rep.finding(
                "E3",
                "NOTE",
                f"{len(ticked)} teachers are ticked for Pragya Bhawan, the official one-year PG sheet names {len(named)}; ticked but not in that sheet: {[c.tname(t) for t in extra]}; in that sheet but not ticked: {[c.tname(t) for t in missing]}",
                term=T,
                repro="teachers.can_use_reserved_halls vs the PG sheet text",
                conf="medium",
            )
    else:
        rep.cannot("official one-year PG sheet not found")
    # ---------------- F: MBA rules
    mba = [cid for cid, coh in tt.cohorts.items() if coh["programme"].startswith("MBA")]
    rule_bal = next((r for r in tt.rules if r["type"] == "balance_days"), None)
    minper = 4
    if rule_bal:
        import json

        minper = json.loads(rule_bal["params"]).get("min", 4)
    badend = badbal = badhall = excused_end = 0
    hall_report = []
    for cid in mba:
        coh = tt.cohorts[cid]
        ss = [s for s in placed if cid in s.cohort_ids and s.cohort_ids == [cid]]
        # one hall per class: lectures (needs a hall) of this class alone
        lec = [s for s in ss if s.kind == "lecture" and s.hall]
        halls_used = Counter(s.hall for s in lec)
        allh = {s.hall for s in ss if s.hall}
        hall_report.append((coh["display_name"], len(halls_used), len(allh)))
        if len(halls_used) > 1:
            badhall += 1
            rep.finding(
                "F",
                "BAD",
                f"{coh['display_name']}: lectures use {len(halls_used)} halls ({', '.join(c.hall_name(h) for h in halls_used)}); rule 'one hall per class' (High)",
                term=T,
                repro="placements of the class's lecture sessions",
                conf="medium",
            )
        for s in ss:
            if s.start + s.dur - 1 > 8:
                # The office's hierarchy: a senior teacher with wishes excuses a late session only when every
                # period of the session is a Preferred cell of that teacher.  A normal/low/high teacher's wish never does.
                who = A.excusing_teacher(tt.teachers, tt.avail, s.teachers, s.periods)
                if who is not None:
                    excused_end += 1
                    rep.finding(
                        "F",
                        "NOTE",
                        f"MBA class ends after 4:35, excused by the senior teacher's wishes: {c.tshort(who)}, {s.batch_name}, {s.code} {s.cname}: {c.describe(s)}",
                        term=T,
                        repro="session ends after P8; its teacher is senior (priority top/highest or Important) and every period of it is a Preferred cell of that teacher",
                    )
                    continue
                badend += 1
                rep.finding("F", "WRONG", f"MBA class ends after 4:35: {c.describe(s)}", term=T)
        # balanced days: for each distinct student timetable (practical half)
        halves = sorted({s.batch_name for s in ss if s.kind == "practical"})
        timetables = (
            [("whole class", [s for s in ss if s.kind != "practical" or not halves])]
            if not halves
            else []
        )
        if halves:
            for h in halves:
                if not re.match(r"^Group [AB]$", h):
                    continue
                timetables.append(
                    (h, [s for s in ss if s.kind != "practical" or s.batch_name == h])
                )
        for nm, sl in timetables:
            per = Counter()
            for s in sl:
                for d, p in s.periods:
                    per[d] += 1
            total = sum(per.values())
            floor = min(minper, math.ceil(7 * total / (10 * 5)))
            floor = min(floor, total // 5) if total else 0
            low = [(DAYN[d], per.get(d, 0)) for d in range(5) if per.get(d, 0) < floor]
            if low:
                badbal += 1
                rep.finding(
                    "F",
                    "BAD",
                    f"{coh['display_name']} ({nm}): days below {floor} periods: {low} (total {total}); 'balanced days' rule",
                    term=T,
                    repro="periods per weekday of the class timetable",
                    conf="medium",
                )

    # morning/afternoon preference stats (info)
    def share(cids, lo, hi):
        tot = sum(s.dur for s in placed if s.cohort_ids and all(x in cids for x in s.cohort_ids))
        inr = sum(
            1
            for s in placed
            if s.cohort_ids and all(x in cids for x in s.cohort_ids)
            for (d, p) in s.periods
            if lo <= p <= hi
        )
        return inr, tot

    mcom = [cid for cid, coh in tt.cohorts.items() if coh["programme"] == "M.Com"]
    a, b = share(mba, 1, 6)
    m1, m2 = share(mcom, 5, 10)
    rep.fact(
        f"{T}: MBA periods in P1-P6 (morning/early afternoon) {a}/{b}; M.Com periods in P5-P10 (afternoon/evening) {m1}/{m2}"
    )
    # practical groups back to back (chains): for a practical component with groups, A and B on one day adjacent
    notchain = 0
    byoff = defaultdict(list)
    for s in placed:
        if s.kind == "practical":
            byoff[s.offering_id].append(s)
    for off_id, sl in byoff.items():
        groups = defaultdict(list)
        for s in sl:
            groups[s.batch_id].append(s)
        if len(groups) < 2:
            continue
        # only MBA classes (single class)
        if not all(s.cohort_ids and all(x in mba for x in s.cohort_ids) for s in sl):
            continue
        times = sorted((s.day, s.start) for s in sl)
        ds = {d for d, p in times}
        ok = len(ds) == 1 and all(b[1] - a[1] <= 1 + 0 or True for a, b in zip(times, times[1:]))
        adj = len(ds) == 1 and max(p for d, p in times) - min(p for d, p in times) <= len(
            sl
        ) - 1 + (1 if any(p in lunch for d, p in times) else 0)
        if not adj:
            notchain += 1
            if notchain <= 8:
                s0 = sl[0]
                rep.finding(
                    "F",
                    "BAD",
                    f"practical groups of {s0.code} ({c.cls_name(s0.cohort_ids[0])}) are not back to back on one day: "
                    + "; ".join(f"{DAYN[s.day]} P{s.start} ({s.batch_name})" for s in sl),
                    term=T,
                    repro="placements of the practical batches",
                    conf="medium",
                )
    rep.row(
        "F",
        "MBA: one hall per class (lectures), end by 4:35, balanced days, practical groups back to back",
        "FAIL" if (badend or badhall or badbal) else ("NOTE" if excused_end else "PASS"),
        f"classes {len(mba)}; halls (lecture halls, all halls) per class {hall_report}; ends after P8: {badend}; {excused_end} excused; unbalanced classes: {badbal}; practical sets not back to back: {notchain}",
        T,
    )
    # ---------------- G items about sessions
    # G6 sessions without a teacher
    noteach = [s for s in tt.sessions if not s.teachers]
    by = Counter((s.code, s.kind) for s in noteach)
    rep.fact(
        f"{T}: sessions without a teacher: {len(noteach)} in {len(by)} course parts: "
        + "; ".join(f"{k[0]} {k[1]} x{v}" for k, v in sorted(by.items()))
    )
    # G9 duplicate sessions
    dup = defaultdict(list)
    for s in placed:
        dup[(s.batch_id, s.day, s.start)].append(s)
    d9 = [v for v in dup.values() if len(v) > 1]
    dup2 = defaultdict(list)
    for s in placed:
        dup2[(tuple(s.cohort_ids), s.code, s.batch_name, s.day, s.start)].append(s)
    d9b = [v for v in dup2.values() if len(v) > 1]
    for v in (d9 + d9b)[:5]:
        rep.finding("G9", "WRONG", f"duplicate sessions: {c.describe(v[0])} twice", term=T)
    rep.row(
        "G9",
        "no duplicate session (same batch twice at the same time)",
        "FAIL" if (d9 or d9b) else "PASS",
        f"{len(d9)} + {len(d9b)}",
        T,
    )
    # G10 practicals in two groups
    comp = defaultdict(list)
    for s in tt.sessions:
        if s.kind == "practical":
            comp[s.component_id].append(s)
    one_group = []
    for cid_, sl in comp.items():
        bset = {s.batch_id for s in sl}
        s0 = sl[0]
        if len(bset) < 2:
            one_group.append(s0)
    for s0 in one_group[:10]:
        rep.finding(
            "G10",
            "WRONG",
            f"practical not in two groups: {s0.code} {c.cls_name(s0.cohort_ids[0]) if s0.cohort_ids else ''} has a single practical batch '{s0.batch_name}'",
            term=T,
        )
    rep.row(
        "G10",
        "every practical is split into two (or more) groups",
        "FAIL" if one_group else "PASS",
        f"{len(comp)} practical components, {len(one_group)} with one batch",
        T,
    )
    # G12 a class with no sessions on a weekday
    empty_days = []
    for cid, coh in tt.cohorts.items():
        days = {d for s in placed if cid in s.cohort_ids for (d, p) in s.periods}
        miss = [DAYN[d] for d in range(5) if d not in days]
        if miss and cid in mba + mcom:
            empty_days.append((coh["display_name"], miss))
    for nm, miss in empty_days:
        rep.finding(
            "G12",
            "BAD",
            f"{nm} has no session on {miss}",
            term=T,
            repro="class sheet weekday row is empty",
        )
    rep.row(
        "G12",
        "no class with an empty weekday",
        "FAIL" if empty_days else "PASS",
        f"{len(empty_days)} classes with an empty weekday",
        T,
    )
    # G7 tutorial teacher also teaches the lecture of that course
    lec_teachers = defaultdict(set)
    for s in tt.sessions:
        if s.kind == "lecture":
            lec_teachers[s.code] |= set(s.teachers)
    same = Counter()
    for s in tt.sessions:
        if s.kind == "tutorial" and s.teachers and set(s.teachers) & lec_teachers[s.code]:
            same[s.code] += 1
    tot_tut = sum(1 for s in tt.sessions if s.kind == "tutorial")
    rep.fact(
        f"{T}: tutorial sessions taught by a teacher who also teaches the lecture of the same course: {sum(same.values())} of {tot_tut} ({len(same)} courses)"
    )
    # G4 tiny groups from DB
    tiny = [
        s
        for s in tt.sessions
        if s.kind in ("tutorial", "practical") and s.headcount <= 5 and s.day is not None
    ]
    if tiny:
        rep.finding(
            "G4",
            "NOTE",
            f"{len(tiny)} tutorial/practical sessions have 5 or fewer students: "
            + "; ".join(
                f"{c.cls_name(s.cohort_ids[0])} {s.code} '{s.batch_name}' = {s.headcount}"
                for s in tiny
            ),
            term=T,
            repro="sessions.headcount of tutorial/practical sessions",
        )
