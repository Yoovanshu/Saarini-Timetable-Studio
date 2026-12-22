"""chk_hard: check A, the hard rules, from the database copy AND the Excel export.

A1 halls   A2 teachers   A3 students (DB units; student sheets are in chk_students)   A4 placement sanity
A5 hall capacity   A6 Pragya Bhawan / Hall A / Hall B   A7 hall-less tutorials <= 15   A8 tutorial groups <= 30 DOC students
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

import audit_db as A
from audit_core import DAYN, Ctx, Report


def run(c: Ctx, rep: Report):
    tt, T = c.tt, c.term
    nper = len(tt.periods)
    placed = [s for s in tt.sessions if s.day is not None]

    # ---- A4: placement sanity (db + excel)
    unplaced = [s for s in tt.sessions if s.day is None]
    badpos = [s for s in placed if not (0 <= s.day <= 4 and 1 <= s.start and s.start + s.dur - 1 <= nper)]
    for s in unplaced[:10]:
        rep.finding("A4", "WRONG", f"session has no day/period: {c.describe(s)}", term=T, repro="placements table has no row for the session in this version")
    for s in badpos[:10]:
        rep.finding("A4", "WRONG", f"session outside Monday-Friday periods 1-{nper}: {c.describe(s)}", term=T)
    xbad = [f for f in c.facts if not (0 <= f.day <= 4 and 1 <= f.period <= nper)]
    if xbad:
        rep.finding("A4", "WRONG", f"{len(xbad)} Excel cells outside Monday-Friday / periods 1-{nper}", term=T)
    # a 2-period session must not straddle the lunch break (period 4 -> 5); report straddles of any gap > 10 min
    gaps = []
    for i in range(len(tt.periods) - 1):
        a, b = tt.periods[i], tt.periods[i + 1]
        gap = (int(b["start"][:2]) * 60 + int(b["start"][3:])) - (int(a["end"][:2]) * 60 + int(a["end"][3:]))
        gaps.append((a["index"], b["index"], gap))
    lunch = [(a, b) for a, b, g in gaps if g >= 20]
    strad = [s for s in placed if any(s.start <= a and s.start + s.dur - 1 >= b for a, b in lunch)]
    for s in strad[:10]:
        rep.finding("A4", "WRONG", f"session straddles the lunch break: {c.describe(s)}", term=T)
    sat = [s for s in placed if s.day >= 5]
    rep.row("A4", "every session has day+period, Mon-Fri, periods 1-%d, none across lunch" % nper,
            "FAIL" if (unplaced or badpos or xbad or strad) else "PASS",
            f"{len(tt.sessions)} sessions, {len(unplaced)} unplaced, {len(sat)} on Saturday/Sunday; lunch gap after period(s) {[a for a, b in lunch]}", T)

    # ---- A1: halls (db + excel hall view)
    occ = defaultdict(list)
    for s in placed:
        if s.hall:
            for p in s.periods:
                occ[(s.hall,) + p].append(s)
    clashes = {k: v for k, v in occ.items() if len(v) > 1}
    for k, v in list(clashes.items())[:15]:
        rep.finding("A1", "WRONG", f"hall {c.hall_name(k[0])} used twice on {DAYN[k[1]]} P{k[2]}: " + " | ".join(c.describe(s) for s in v), term=T)
    xocc = Counter()
    for f in c.facts:
        if f.view == "hall":
            xocc[(f.owner, f.day, f.period)] += 1
    xclash = {k: n for k, n in xocc.items() if n > 1}
    for k, n in list(xclash.items())[:10]:
        rep.finding("A1", "WRONG", f"Excel hall sheet {k[0]}: {n} blocks on {DAYN[k[1]]} P{k[2]}", term=T)
    rep.row("A1", "no hall used by two sessions at once (db + excel hall sheets)", "FAIL" if (clashes or xclash) else "PASS",
            f"db clashes {len(clashes)}, excel clashes {len(xclash)}; {sum(1 for s in placed if s.hall)} hall sessions", T)

    # ---- A2: teachers (db + excel teacher view)
    tocc = defaultdict(list)
    for s in placed:
        for t in s.teachers:
            for p in s.periods:
                tocc[(t,) + p].append(s)
    tcl = {k: v for k, v in tocc.items() if len(v) > 1}
    for k, v in list(tcl.items())[:15]:
        rep.finding("A2", "WRONG", f"teacher {c.tname(k[0])} in two sessions on {DAYN[k[1]]} P{k[2]}: " + " | ".join(c.describe(s) for s in v), term=T)
    xt = Counter()
    for f in c.facts:
        if f.view == "teacher":
            xt[(f.owner, f.day, f.period)] += 1
    xtcl = {k: n for k, n in xt.items() if n > 1}
    for k, n in list(xtcl.items())[:10]:
        rep.finding("A2", "WRONG", f"Excel teacher sheet {k[0]}: {n} blocks on {DAYN[k[1]]} P{k[2]}", term=T)
    rep.row("A2", "no teacher in two sessions at once (db + excel teacher sheets)", "FAIL" if (tcl or xtcl) else "PASS",
            f"db {len(tcl)}, excel {len(xtcl)}; {len({t for s in placed for t in s.teachers})} teachers placed", T)

    # ---- A3: DB-level student units
    units = A.build_units(tt)
    bad_units = 0
    elective_clash = defaultdict(set)  # (class, elective key) -> {(section, text)}
    for u in units:
        coh = tt.cohorts[u.cohort]
        ss = [s for s in placed if A.session_applies(u, s)]
        occ = defaultdict(list)
        for s in ss:
            for p in s.periods:
                occ[p].append(s)
        for p, v in occ.items():
            if len(v) > 1:
                bad_units += 1
                if u.code is None and u.electives:
                    # a class whose students' elective choices are not stored: a student who takes this option clashes
                    key = (coh["display_name"], ",".join(sorted(u.electives)))
                    comp = [s for s in v if not (s.audience and any("electives" in cl and set(cl["electives"]) & u.electives for cl in s.audience))]
                    el = [s for s in v if s not in comp]
                    if comp and el:
                        elective_clash[key].add((u.section, f"{DAYN[p[0]]} P{p[1]}: {comp[0].code} {comp[0].kind} vs {el[0].code}"))
                    continue
                if bad_units <= 10:
                    rep.finding("A3", "WRONG", f"student unit {u.label} double-booked on {DAYN[p[0]]} P{p[1]}: " + " | ".join(c.describe(s) for s in v), term=T)
    by_class = defaultdict(list)
    for (cls_, key), items in sorted(elective_clash.items()):
        by_class[cls_].append((key, items))
    for cls_, lst in by_class.items():
        detail = "; ".join(f"{k}: " + ", ".join(sorted({f"{sec} {txt}" for sec, txt in items})[:3]) for k, items in lst)
        rep.finding("A3", "WRONG", f"{cls_}: {len(lst)} elective option(s) are placed on top of compulsory sessions of the same class, so a student who chooses them has a clash (the database holds no enrolment for them, so the timetable cannot promise otherwise): {detail}",
                    term=T, repro="for each elective key, sessions of the compulsory courses of a section + the elective sessions, same day and period", conf="medium",
                    where="the class page itself shows both sessions in one cell")
    rep.row("A3a", "no student unit double-booked (DB: class x section x combination code x split; classes without stored choices: each elective option separately)", "FAIL" if (bad_units) else "PASS",
            f"{len(units)} units checked, {bad_units} overlaps ({sum(len(v) for v in elective_clash.values())} of them elective-vs-compulsory in classes without stored elective choices)", T)

    # ---- A5: capacity
    over = []
    for s in placed:
        if s.hall:
            cap = tt.halls[s.hall]["capacity"]
            if s.headcount > cap:
                over.append((s, cap))
    seen = set()
    for s, cap in sorted(over, key=lambda x: -x[0].headcount):
        key = (s.code, s.headcount, s.hall)
        if key in seen:
            continue
        seen.add(key)
        pct = (s.headcount - cap) / cap * 100
        rep.finding("A5", "BAD" if pct > 10 else "NOTE",
                    f"{s.code} {s.kind} '{s.batch_name}' headcount {s.headcount} in {c.hall_name(s.hall)} with {cap} seats (+{pct:.1f}%)",
                    where=c.describe(s), repro="sessions.headcount vs halls.capacity", term=T)
    rep.row("A5", "hall seats >= headcount (every placed session)", "FAIL" if over else "PASS",
            f"{len(over)} sessions over capacity ({len(seen)} distinct course/hall pairs); solver_settings.capacity_tolerance is 10%", T)

    # ---- A6: Pragya + Hall A/B
    prag = [h for h in tt.halls.values() if h["name"].lower().startswith("pragya")]
    prag_ids = {h["id"] for h in prag}
    inprag = [s for s in placed if s.hall in prag_ids]
    for s in inprag[:10]:
        rep.finding("A6", "WRONG", f"placement in Pragya Bhawan: {c.describe(s)}", term=T)
    pr_x = [f for f in c.facts if f.view == "hall" and f.owner.lower().startswith("pragya")]
    pr_d = [f for f in c.facts if f.hall.lower().startswith("pragya")]
    if pr_x or pr_d:
        rep.finding("A6", "WRONG", f"Excel shows {len(pr_x)} Pragya Bhawan hall-sheet cells and {len(pr_d)} cells with a Pragya hall line", term=T)
    names_bad = [h["name"] for h in tt.halls.values() if re.fullmatch(r"(?i)hall [a-z]", h["name"].strip())]
    active_other = [h["name"] for h in tt.halls.values() if h["is_active"] and not re.fullmatch(r"Hall (1[0-2]|[1-9])|Pragya Bhawan", h["name"])]
    if names_bad:
        rep.finding("A6", "WRONG", f"hall named Hall A/B-style exists in halls table: {names_bad}", term=T)
    if active_other:
        rep.finding("A6", "WRONG", f"active halls besides Hall 1-12 and one Pragya Bhawan: {active_other}", term=T)
    texts = [t for (_, _, _, t) in c.xinfo["cells_text"]] + list(c.xinfo["sheets"].keys())
    hallab = sum(len(re.findall(r"\bHall [AB]\b", t)) for t in texts)
    if hallab:
        rep.finding("A6", "WRONG", f"'Hall A'/'Hall B' text in {hallab} Excel cells", term=T)
    pdf_text = "\n".join(l["text"] for pg in c.pdf_pages.values() for l in pg)
    hallab_p = len(re.findall(r"\bHall [AB]\b", pdf_text))
    if hallab_p:
        rep.finding("A6", "WRONG", f"'Hall A'/'Hall B' text {hallab_p} times in the PDF", term=T)
    rep.row("A6", "Pragya Bhawan unused (id %s); no 'Hall A/B'; halls = Hall 1-12 + one Pragya" % ",".join(map(str, sorted(prag_ids))),
            "FAIL" if (inprag or pr_x or pr_d or names_bad or active_other or hallab or hallab_p) else "PASS",
            f"{len(inprag)} Pragya placements, Hall A/B in excel {hallab} / pdf {hallab_p}, {len(prag)} Pragya hall record(s), {len(tt.halls)} hall records", T)

    # ---- A7: hall-less sessions
    nohall = [s for s in placed if not s.hall]
    nh_bad = [s for s in nohall if s.kind != "tutorial"]
    for s in nh_bad[:10]:
        rep.finding("A7", "WRONG", f"non-tutorial session without a hall: {c.describe(s)}", term=T)
    big = [s for s in nohall if s.kind == "tutorial" and s.headcount > 15]
    for s in big[:10]:
        rep.finding("A7", "WRONG", f"tutorial without a hall has {s.headcount} students (limit 15): {c.describe(s)}", term=T)
    rep.row("A7", "hall-less sessions are tutorials of at most 15 students", "FAIL" if (nh_bad or big) else "PASS",
            f"{len(nohall)} hall-less sessions; largest {max([s.headcount for s in nohall], default=0)}", T)

    # ---- A8: tutorial group size (department students)
    tut = [s for s in tt.sessions if s.kind == "tutorial"]
    tbig = [s for s in tut if s.headcount > 30]
    for s in tbig[:10]:
        rep.finding("A8", "WRONG", f"tutorial group of {s.headcount} (> 30): {c.describe(s)}", term=T)
    rep.row("A8a", "every tutorial group <= 30 department students (database headcount)", "FAIL" if tbig else "PASS",
            f"{len(tut)} tutorial sessions, max headcount {max([s.headcount for s in tut], default=0)}", T)
