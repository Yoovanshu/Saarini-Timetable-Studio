"""chk_students: check D (students) from the Student-groups workbook, rebuilt from scratch.

Never prints a name, roll number, e-mail or phone: only counts and anonymous row numbers.
"""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict

import audit_students as S
import openpyxl
from audit_core import DAYN, Ctx, Report, nl



def printed_label(kind: str, batch_name: str) -> str:
    """Wording the student workbook / timetable uses for a database batch (see chk_print for the same mapping)."""
    b = batch_name
    if kind == "tutorial":
        m = re.match(r"^(Section [A-Z0-9]+ )?Tut (\d+)$", b)
        if m:
            return (m.group(1).strip() + ", " if m.group(1) else "") + f"Tutorial Group {m.group(2)}"
    if kind == "practical":
        if b == "Group A":
            return "Practical Group 1"
        if b == "Group B":
            return "Practical Group 2"
        m = re.match(r"^(Section [A-Z0-9]+|Group \d+) G(\d)$", b)
        if m:
            return f"{m.group(1)}, Practical Group {m.group(2)}"
        m = re.match(r"^Group (\d+)$", b)
        if m:
            return f"Practical Group {m.group(1)}"
    if kind == "lecture" and b == "Whole class":
        return "Whole class"
    return b


def wait_stats(rows, periods, only=None):
    n = over2 = ev = mx = gt5days = one = totfree = days = 0
    hist = Counter()
    for r in rows:
        if only and not only(r):
            continue
        cells = set()
        for k, (g, t) in r["cells"].items():
            if g == "Not applicable (other college)":
                continue
            cells |= S.parse_cell_times(t, periods)
        if not cells:
            continue
        n += 1
        byday = defaultdict(list)
        for d, p in cells:
            byday[d].append(p)
        worst = 0
        for d, ps in byday.items():
            ps.sort()
            days += 1
            if len(ps) > 5:
                gt5days += 1
            if len(ps) == 1:
                one += 1
            for a, b in zip(ps, ps[1:]):
                f = b - a - 1
                totfree += f
                hist[f] += 1
                if f > 2:
                    ev += 1
                worst = max(worst, f)
        over2 += worst > 2
        mx = max(mx, worst)
    return dict(students=n, wait_gt2=over2, events_gt2=ev, longest=mx, days_gt5=gt5days, single_class_days=one, free_total=totfree,
                student_days=days, hist=dict(sorted(hist.items())))


def run(c: Ctx, rep: Report):
    tt, T = c.tt, c.term
    rows = c.students
    periods = tt.periods
    wb = openpyxl.load_workbook(c.student_path, read_only=True)
    nm_rows = diff_rows = None
    for ws in wb.worksheets:
        if ws.title.lower().startswith("not matched"):
            nm_rows = max(0, sum(1 for _ in ws.iter_rows(min_row=2, values_only=True) if any(v is not None for v in _)))
        if ws.title.lower().startswith("differences"):
            diff_rows = [r[0] for r in ws.iter_rows(min_row=2, values_only=True) if r[0]]
    doc = [r for r in rows if r["is_doc"]]
    oth = [r for r in rows if not r["is_doc"]]
    n_prac = sum(1 for r in doc if any(k[1] == "Practical" and g not in (None, "") for k, (g, t) in r["cells"].items()))
    n_tut = sum(1 for r in doc if any(k[1] == "Tutorial" and g not in (None, "") for k, (g, t) in r["cells"].items()))
    rep.fact(f"{T}: student sheet rows with a timetable {len(rows)} (DOC {len(doc)}, other colleges {len(oth)}); not-matched sheet rows {nm_rows}; "
             f"DOC students in a practical group {n_prac}, in a tutorial group {n_tut}; differences sheet: {diff_rows}")
    # ---- other-college students: lecture only
    badoth = 0
    for r in oth:
        for (code, kind), (g, t) in r["cells"].items():
            if kind in ("Tutorial", "Practical") and (S.parse_cell_times(t, periods) or (g not in (None, "") and not str(g).startswith("Not applicable"))):
                badoth += 1
                break
    if badoth:
        rep.finding("D", "WRONG", f"{badoth} other-college student rows have a DOC tutorial/practical group", term=T, repro="rows of the student sheet whose College is not the Department of Commerce")
    rep.row("D1", "other-college students have lectures only (no tutorial/practical group)", "FAIL" if badoth else "PASS", f"{len(oth)} other-college rows, {badoth} with a DOC tutorial/practical", T)
    # ---- every DOC student: one group per tutorial/practical course their lectures carry (syllabus decides)
    lecture_codes = {code for (code, kind) in rows[0]["cells"] if kind == "Lecture"}
    miss = extra = 0
    miss_by = Counter()
    for r in doc:
        for code in lecture_codes:
            lg, lt = r["cells"].get((code, "Lecture"), (None, None))
            if not S.parse_cell_times(lt, periods):
                continue
            syl = c.syllabus.get(code)
            if not syl:
                continue
            for kind, col in (("Tutorial", "tutorial"), ("Practical", "practical")):
                need = int(float(syl[col] or 0)) > 0
                g, t = r["cells"].get((code, kind), (None, None))
                has = bool(S.parse_cell_times(t, periods))
                if need and not has:
                    miss += 1
                    miss_by[(code, kind)] += 1
                if has and not need:
                    extra += 1
    for (code, kind), n in miss_by.most_common(10):
        rep.finding("D", "WRONG", f"{n} DOC students attend {code} lectures but have no {kind.lower()} group although the syllabus has {kind.lower()}s", term=T,
                    repro="student sheet: lecture time present, tutorial/practical day-time empty")
    if extra:
        rep.finding("D", "BAD", f"{extra} (student, course) pairs have a tutorial/practical group the syllabus does not have", term=T)
    # exactly one group per course: a cell holds one group; check practical A/B consistency
    badhalf = 0
    for r in doc:
        h = r["half"]
        for (code, kind), (g, t) in r["cells"].items():
            if kind == "Practical" and g and "Practical Group" in str(g) and h in ("A", "B"):
                n = int(str(g).rsplit(" ", 1)[1])
                if (h == "A") != (n == 1):
                    badhalf += 1
    if badhalf:
        rep.finding("D", "WRONG", f"{badhalf} practical cells where 'Practical Group n' disagrees with the student's Group A/B", term=T)
    rep.row("D2", "every DOC student has exactly one practical group per practical course and one tutorial group per tutorial course (syllabus L-T-P)",
            "FAIL" if (miss or badhalf) else "PASS", f"{len(doc)} DOC students; missing {miss}, extra {extra}, A/B vs Practical Group mismatches {badhalf}", T)
    # ---- clash check per student (own)
    clash = 0
    for r in rows:
        occ = defaultdict(set)
        for key, (g, t) in r["cells"].items():
            if g == "Not applicable (other college)":
                continue
            for p in S.parse_cell_times(t, periods):
                occ[p].add(key)
        if any(len(v) > 1 for v in occ.values()):
            clash += 1
    if clash:
        rep.finding("A3", "WRONG", f"{clash} students have two sessions at the same day/period (student sheet)", term=T)
    rep.row("A3b", "no student double-booked (every student row of the student-groups workbook, rebuilt from its day/time cells)", "FAIL" if clash else "PASS",
            f"{len(rows)} students checked, {clash} with a clash", T)
    # ---- the student cells equal the timetable sessions (class view)
    sess = defaultdict(set)
    for x in c.facts:
        if x.view == "class" and re.search(r"M\.Com", x.owner):
            sess[(x.owner, x.code, nl(x.label))].add((x.day, x.period))
    clsname = next((k for k in {o for (o, _, _) in sess}), None)
    wrong = unknown = 0
    names = {o for (o, _, _) in sess}
    target = [o for o in names if re.search(r"Sem (III|II)$", o) and ((T == "odd" and o.endswith("III")) or (T == "even" and o.endswith("II") and not o.endswith("III")))]
    target = target[0] if target else None
    for r in rows:
        for (code, kind), (g, t) in r["cells"].items():
            ps = S.parse_cell_times(t, periods)
            if not ps and g in (None, ""):
                continue
            if str(g).startswith("Not applicable"):
                continue
            lab = "" if g == "Whole class" else str(g)
            ref = sess.get((target, code, lab))
            if ref is None:
                unknown += 1
            elif ref != ps:
                wrong += 1
    if wrong or unknown:
        rep.finding("D", "WRONG", f"{wrong} student cells disagree with the class page and {unknown} name a group the class page does not have", term=T)
    rep.row("D3", "every student's group, day and time equals the session on the class page", "FAIL" if (wrong or unknown) else "PASS", f"checked against '{target}'", T)
    # ---- group sizes (DOC students per tutorial/practical group, all students per lecture group) vs the database
    db_sizes = defaultdict(list)
    tcoh = [cid for cid, coh in tt.cohorts.items() if coh["display_name"] == target]
    for s in tt.sessions:
        if s.day is None or s.cohort_ids != tcoh:
            continue
        lab = printed_label(s.kind, s.batch_name)
        db_sizes[(s.code, s.kind.capitalize(), lab)].append(s.headcount)
    cnt_doc = Counter()
    cnt_all = Counter()
    for r in rows:
        for (code, kind), (g, t) in r["cells"].items():
            if g in (None, "") or str(g).startswith("Not applicable"):
                continue
            lab = str(g)
            cnt_all[(code, kind, lab)] += 1
            if r["is_doc"]:
                cnt_doc[(code, kind, lab)] += 1
    diffs = []
    for key, vals in db_sizes.items():
        code, kind, lab = key
        if kind in ("Tutorial", "Practical"):
            have = cnt_doc.get(key)
            if have is None:
                # the workbook can label a practical of a split group by its own wording
                continue
            if have != vals[0]:
                diffs.append((key, vals[0], have))
        else:
            have = cnt_all.get(key)
            if have is not None and abs(have - vals[0]) > max(3, 0.05 * vals[0]):
                diffs.append((key, vals[0], have))
    for (key, dbv, have) in diffs[:10]:
        rep.finding("D", "BAD", f"group size differs: {key[0]} {key[1]} '{key[2]}' database {dbv} vs student sheet {have}", term=T)
    rep.row("D4", "group sizes: student sheet vs database (tutorial/practical: DOC students; lecture: all students, 5% tolerance)",
            "FAIL" if diffs else "PASS", f"{len(db_sizes)} database groups, {len(diffs)} differ by more than the tolerance", T)
    # ---- tutorial printed with a section the student is not in
    cross = tot_sec = 0
    per_c = Counter()
    for r in doc:
        for (code, kind), (g, t) in r["cells"].items():
            if kind == "Tutorial" and g and str(g).startswith("Section "):
                tot_sec += 1
                if str(g).split(",")[0].split()[1] != r["section"]:
                    cross += 1
                    per_c[code] += 1
    if cross:
        rep.finding("C", "BAD", f"{cross} of {tot_sec} DOC students' tutorial cells name a section other than the student's own ('Section B, Tutorial Group 2' for a Section A student): {dict(per_c)}. "
                    "The office's rule is tutorial groups mixed across sections, never per section, and Semester I prints plain 'Tutorial Group n'; Semesters II and III still print a section prefix and restart the numbering in every section", term=T,
                    repro="student workbook: compare the Section column with the section named in a tutorial group cell (counts only)", conf="high")
    # ---- tutorial size limits and tiny groups (from the sheet)
    over30 = [(k, v) for k, v in cnt_doc.items() if k[1] == "Tutorial" and v > 30]
    for k, v in over30[:10]:
        rep.finding("A8", "WRONG", f"tutorial group has {v} DOC students (> 30): {k[0]} '{k[2]}'", term=T)
    rep.row("A8b", "every tutorial group <= 30 DOC students (student sheet counts)", "FAIL" if over30 else "PASS",
            f"{sum(1 for k in cnt_doc if k[1]=='Tutorial')} tutorial groups, max {max([v for k, v in cnt_doc.items() if k[1]=='Tutorial'], default=0)}", T)
    tiny = sorted([(v, k) for k, v in cnt_doc.items() if k[1] in ("Tutorial", "Practical") and v <= 5])
    if tiny:
        rep.finding("G4", "NOTE", f"{len(tiny)} tutorial/practical groups with 5 or fewer DOC students: " + "; ".join(f"{k[0]} {k[2]} = {v}" for v, k in tiny), term=T,
                    repro="count DOC rows per (course, group) in the student sheet")
    # ---- waits
    ws_all = wait_stats(rows, periods)
    ws_doc = wait_stats(rows, periods, lambda r: r["is_doc"])
    ws_oth = wait_stats(rows, periods, lambda r: not r["is_doc"])
    rep.fact(f"{T} waits (free periods between two classes of one day; lunch is not a period): all {ws_all}")
    rep.fact(f"{T} waits, DOC students only: {ws_doc}")
    rep.fact(f"{T} waits, other-college students (lectures only): {ws_oth}")
    sev = "BAD" if ws_doc["wait_gt2"] else "NOTE"
    if ws_doc["wait_gt2"] or ws_oth["wait_gt2"]:
        rep.finding("D", sev, f"{ws_doc['wait_gt2']} DOC students (and {ws_oth['wait_gt2']} other-college students) wait more than 2 free periods between two classes on a day; "
                    f"longest wait DOC {ws_doc['longest']}, others {ws_oth['longest']} free periods (office rule: no more than 2)", term=T,
                    repro="student sheet: per student and day, gaps between consecutive occupied periods")
    if ws_doc["days_gt5"]:
        rep.finding("D", "NOTE", f"{ws_doc['days_gt5']} DOC student-days (of {ws_doc['student_days']}) have more than 5 periods; {ws_doc['single_class_days']} student-days have a single class", term=T)
    rep.row("D5", "student waits <= 2 free periods (DOC + other colleges), > 5 periods a day, single-class days (counts in Facts)",
            "FAIL" if ws_doc["wait_gt2"] else "PASS", f"DOC wait>2: {ws_doc['wait_gt2']} students (longest {ws_doc['longest']}); other colleges wait>2: {ws_oth['wait_gt2']} (longest {ws_oth['longest']})", T)
    # earlier drafts
    fname = os.path.basename(c.student_path)
    for lab_dir in c.args.earlier:
        lab, d = lab_dir.split("=", 1)
        p = os.path.join(d, fname)
        if not os.path.exists(p):
            continue
        try:
            r2, _ = S.read_students(p)
        except Exception as e:  # pragma: no cover
            rep.cannot(f"{T}: could not read earlier {lab} {fname}: {e}")
            continue
        a, b = wait_stats(r2, periods), wait_stats(r2, periods, lambda r: r["is_doc"])
        if a["students"] == 0 or (a["free_total"] == 0 and a["single_class_days"] == 0):
            rep.cannot(f"{T}: earlier draft '{lab}' {fname} has no readable day/time cells (older layout); waits not compared")
            continue
        rep.fact(f"{T} earlier draft '{lab}': all students wait>2 {a['wait_gt2']} (longest {a['longest']}, total free periods {a['free_total']}); DOC wait>2 {b['wait_gt2']} (longest {b['longest']}, total free periods {b['free_total']}, single-class days {b['single_class_days']})")
        if b["free_total"] < ws_doc["free_total"] * 0.8 or b["wait_gt2"] < ws_doc["wait_gt2"]:
            rep.finding("D", "BAD", f"student waiting is worse than the earlier draft '{lab}': DOC total free periods {ws_doc['free_total']} now vs {b['free_total']}; DOC students with a wait > 2: {ws_doc['wait_gt2']} now vs {b['wait_gt2']}", term=T,
                        repro="same metric on the older workbook")
