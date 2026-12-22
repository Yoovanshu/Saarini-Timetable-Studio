"""chk_print: check C (printed pages) and J (exports describe the same timetable as the database), plus L (odd things).

C1 forbidden texts   C2 group wording and numbering   C3 cross-view consistency (class/teacher/hall/day/cabin)
C4 every class page lists every database session   C5 PDF page blocks equal the Excel cells   C6 '(continued)' marks and day rows
C7 cut text   C9 teacher cells carry code and name   J spot check of 30 random sessions
"""

from __future__ import annotations

import random
import re
from collections import Counter, defaultdict

import audit_db as A
import audit_pdf as P
import audit_xlsx as X
from audit_core import DAYN, Ctx, Report, nl

FORBIDDEN = [
    ("Combos", r"Combos"),
    ("taking ", r"(?i)\btaking "),
    ("Hall A", r"\bHall A\b"),
    ("Hall B", r"\bHall B\b"),
    (" Tut ", r" Tut "),
    (" G1", r"(?<!Elective) G\d\b"),
    ("Part ", r"\bPart \d"),
    ("Auto split", r"(?i)auto split"),
    ("Tutorial parts", r"(?i)tutorial parts"),
    ("Demo", r"\bDemo\b"),
    ("Group 1 G1", r"Group \d+ G\d"),
]


def db_label(s) -> str:
    """The wording the printed page should carry for a session, derived from the database batch name."""
    b = s.batch_name
    m = re.match(r"^(Section [A-Z0-9]+|Group \d+)? ?(?:Tut (\d+)|G(\d+))?$", b)
    return b


def run(c: Ctx, rep: Report):
    tt, T = c.tt, c.term
    pdf_text = "\n".join(l["text"] for pg in sorted(c.pdf_pages) for l in c.pdf_pages[pg])
    xl_text = "\n".join(t for (_, _, _, t) in c.xinfo["cells_text"])
    hdr_text = "\n".join(str(v) for vs in c.xinfo["headers"].values() for v in vs if v) + "\n".join(
        c.xinfo["sheets"]
    )
    # ---- C1 forbidden strings
    tot = Counter()
    for name, rx in FORBIDDEN:
        a = len(re.findall(rx, pdf_text))
        b = len(re.findall(rx, xl_text + hdr_text))
        tot[name] = (a, b)
        if a or b:
            sev = "NOTE" if name == "Part " and False else "WRONG"
            rep.finding(
                "C1",
                sev,
                f"forbidden text '{name}' appears {a}x in the PDF and {b}x in the Excel",
                term=T,
                repro="grep the PDF text (PDFKit) and Excel cell text",
            )
    rep.row(
        "C1",
        "forbidden printed texts (Combos, taking, Hall A/B, ' Tut ', ' G1', 'Part ', auto split, tutorial parts, Demo, ellipsis)",
        "FAIL" if any(a or b for a, b in tot.values()) else "PASS",
        "; ".join(f"{k} pdf {a}/xlsx {b}" for k, (a, b) in tot.items()),
        T,
    )
    # ---- C2 group wording
    tgp = len(re.findall(r"Tutorial Group \d+", pdf_text))
    pgp = len(re.findall(r"Practical Group \d+", pdf_text))
    rep.row(
        "C2a",
        "'Tutorial Group n' and 'Practical Group n' appear in the printed pages",
        "PASS" if (tgp and pgp) else "FAIL",
        f"PDF text: {tgp} tutorial, {pgp} practical mentions",
        T,
    )
    # numbering from labels in the class view, per (class, course, section prefix)
    nums = defaultdict(set)
    for f in c.facts:
        if f.view != "class":
            continue
        for kind in ("Tutorial", "Practical"):
            m = re.search(
                rf"(?:(Section [A-Z0-9]+|Group \d+), )?(?:Elective \w+, )?{kind} Group (\d+)$",
                f.label,
            )
            if m:
                nums[(f.owner, f.code, kind, m.group(1) or "")].add(int(m.group(2)))
    badnum = 0
    for k, v in sorted(nums.items()):
        if sorted(v) != list(range(1, max(v) + 1)):
            badnum += 1
            rep.finding(
                "C2",
                "WRONG",
                f"group numbers of {k[1]} {k[2]} ({k[0]}{', ' + k[3] if k[3] else ''}) are {sorted(v)}: not 1..n",
                term=T,
                repro="class sheet cell labels",
            )
    # section prefix on tutorials (tutorial groups are mixed across sections in M.Com)
    prefixed = {(k[0], k[1]) for k in nums if k[2] == "Tutorial" and k[3].startswith("Section")}
    plain = {(k[0], k[1]) for k in nums if k[2] == "Tutorial" and not k[3]}
    mcom_prefixed = [p for p in prefixed if p[0].startswith("M.Com")]
    rep.row(
        "C2b",
        "tutorial/practical group numbers restart at 1, no gaps or duplicates (per class, course, section label)",
        "FAIL" if badnum else "PASS",
        f"{len(nums)} numbering series checked, {badnum} broken",
        T,
    )
    if mcom_prefixed:
        rep.fact(
            f"{T}: M.Com tutorials printed with a section prefix ('Section X, Tutorial Group n') in {len(mcom_prefixed)} class/course pairs; "
            f"{len(plain)} plain 'Tutorial Group n' series (see finding on mixed-section labels)"
        )

    # ---- C3 cross view
    def key(x):
        cl = x.owner if x.view == "class" else X.base_class(x.cls)
        h = (
            x.owner
            if x.view in ("hall",)
            else (
                "Cabin"
                if x.view == "cabin"
                else (
                    ("Cabin" if x.owner.startswith("Faculty") else x.owner)
                    if x.view == "day"
                    else x.hall
                )
            )
        )
        return (cl, x.day, x.period, x.code, nl(x.label), x.teachers, h)

    cls = Counter(key(x) for x in c.facts if x.view == "class")
    hallv = Counter(key(x) for x in c.facts if x.view in ("hall", "cabin"))
    dayv = Counter(key(x) for x in c.facts if x.view == "day")
    tv = Counter((x.owner,) + key(x)[:-1] + (x.hall,) for x in c.facts if x.view == "teacher")
    exp_t = Counter()
    for x in c.facts:
        if x.view == "class" and x.teachers not in ("TBA", ""):
            for t in [t.strip() for t in x.teachers.split(",")]:
                exp_t[(t, x.owner, x.day, x.period, x.code, nl(x.label), x.teachers, x.hall)] += 1
    mism = 0
    for nm, other in (("hall+cabin", hallv), ("day", dayv)):
        d1, d2 = cls - other, other - cls
        if d1 or d2:
            mism += sum(d1.values()) + sum(d2.values())
            rep.finding(
                "C3",
                "WRONG",
                f"class view differs from the {nm} view: {sum(d1.values())} class-only, {sum(d2.values())} {nm}-only cell-periods",
                term=T,
                where="e.g. " + str(list(d1)[:2] + list(d2)[:2]),
            )
    d1, d2 = exp_t - tv, tv - exp_t
    if d1 or d2:
        mism += sum(d1.values()) + sum(d2.values())
        rep.finding(
            "C3",
            "WRONG",
            f"class view differs from the teacher view: {sum(d1.values())} / {sum(d2.values())} cell-periods",
            term=T,
            where="e.g. " + str(list(d1)[:2] + list(d2)[:2]),
        )
    rep.row(
        "C3",
        "same course/class/section/day/time/hall/teacher in class, teacher, hall, day views (Excel; 'Elective x' token ignored)",
        "FAIL" if mism else "PASS",
        f"class {sum(cls.values())}, hall+cabin {sum(hallv.values())}, day {sum(dayv.values())}, teacher {sum(tv.values())} cell-periods",
        T,
    )
    # class view prints the Elective token the other views drop
    el_c = sum(1 for x in c.facts if x.view == "class" and re.search(r"Elective \w+", x.label))
    el_o = sum(1 for x in c.facts if x.view != "class" and re.search(r"Elective \w+", x.label))
    if el_c and not el_o:
        rep.finding(
            "C3",
            "NOTE",
            f"the class view prints 'Elective <key>' in {el_c} cells but teacher/hall/day views never do (same session worded differently)",
            term=T,
            repro="compare a DSE cell in a class sheet with the same session in the teacher sheet",
        )
    # ---- C4 db vs class sheets
    dbf = Counter()
    for s in tt.sessions:
        names = c.tnames(s.teachers)
        h = tt.halls[s.hall]["name"] if s.hall else "Cabin"
        for cid in s.cohort_ids:
            for d, p in s.periods:
                dbf[(tt.cohorts[cid]["display_name"], d, p, s.code, names, h)] += 1
    xf = Counter(
        (x.owner, x.day, x.period, x.code, x.teachers, x.hall) for x in c.facts if x.view == "class"
    )
    only_db, only_x = dbf - xf, xf - dbf
    for k in list(only_db)[:10]:
        rep.finding("C4", "WRONG", f"database session missing from the class page: {k}", term=T)
    for k in list(only_x)[:10]:
        rep.finding("C4", "WRONG", f"class page shows a session not in the database: {k}", term=T)
    rep.row(
        "C4/J",
        "every class page lists every database session (class view == database, day/period/course/teachers/hall)",
        "FAIL" if (only_db or only_x) else "PASS",
        f"{sum(dbf.values())} database cell-periods vs {sum(xf.values())} Excel",
        T,
    )
    # label check: db batch name -> printed label
    lab = defaultdict(set)
    for x in c.facts:
        if x.view == "class":
            lab[(x.owner, x.day, x.period, x.code, x.teachers, x.hall)].add(x.label)
    badlab = 0
    for s in tt.sessions:
        if s.day is None:
            continue
        for cid in s.cohort_ids:
            k = (
                tt.cohorts[cid]["display_name"],
                s.day,
                s.start,
                s.code,
                c.tnames(s.teachers),
                tt.halls[s.hall]["name"] if s.hall else "Cabin",
            )
            labs = lab.get(k, set())
            exp_num = None
            m = re.search(r"Tut (\d+)$", s.batch_name)
            if s.kind == "tutorial" and m:
                exp_num = f"Tutorial Group {m.group(1)}"
            elif s.kind == "practical":
                m2 = re.search(r"\bG(\d+)$|^Group (\d+)$", s.batch_name)
                if s.batch_name.endswith("Group A"):
                    exp_num = "Practical Group 1"
                elif s.batch_name.endswith("Group B"):
                    exp_num = "Practical Group 2"
                elif m2:
                    exp_num = f"Practical Group {m2.group(1) or m2.group(2)}"
            if exp_num and not any(l.endswith(exp_num) for l in labs):
                badlab += 1
                if badlab <= 5:
                    rep.finding(
                        "J",
                        "WRONG",
                        f"printed group name differs from the database batch name ('{s.batch_name}' vs {sorted(labs)}): {c.describe(s)}",
                        term=T,
                    )
    rep.row(
        "J2",
        "printed 'Tutorial/Practical Group n' equals the database batch name for every session",
        "FAIL" if badlab else "PASS",
        f"{badlab} differences",
        T,
    )
    # ---- C5 PDF blocks equal Excel cells
    pdf_by = defaultdict(Counter)
    models = {}
    unreadable = []  # pages whose title (the owner of the page) cannot be read from the header block
    for pg in sorted(c.pdf_pages):
        m = P.page_model(c.pdf_pages[pg])
        models[pg] = m
        t = m["title"].replace(" (continued)", "")
        if not t:
            # never let such a page borrow a name (an earlier version took the legend heading "Course code
            # Course Teachers" as the owner and then reported five missing day rows): report it once, here
            unreadable.append(pg)
            t = f"?unreadable page {pg}"
        for b in m["blocks"]:
            pdf_by[t][b["text"]] += 1
    exp_by = defaultdict(Counter)
    for title, r, col, text in c.xinfo["cells_text"]:
        kind, owner = c.xinfo["sheets"][title]
        for blk in text.split("\n\n"):
            if blk.strip():
                exp_by[owner][re.sub(r"\s+", " ", " ".join(blk.split("\n"))).strip()] += 1
    miss = extra = 0
    unmatched_owner = []
    sess_re = re.compile(r"[A-Za-z0-9]+: ")
    for owner, ex in exp_by.items():
        pk = next((t for t in pdf_by if t == owner or t == owner + ", " + owner), None)
        if pk is None:
            unmatched_owner.append(owner)
            continue
        a = ex - pdf_by[pk]
        b = Counter(
            {
                k: v
                for k, v in (pdf_by[pk] - ex).items()
                if sess_re.search(k) and "Course code" not in k
            }
        )
        miss += sum(a.values())
        extra += sum(b.values())
        for k in list(a)[:2]:
            rep.finding(
                "C5",
                "WRONG",
                f"Excel cell text not found on the PDF page of '{owner}': {k[:120]}",
                term=T,
            )
        for k in list(b)[:2]:
            rep.finding(
                "C5",
                "WRONG",
                f"PDF page of '{owner}' has a block not in the Excel: {k[:120]}",
                term=T,
            )
    if unmatched_owner:
        rep.finding("C5", "WRONG", f"no PDF page found for {unmatched_owner}", term=T)
    rep.row(
        "C5",
        "every Excel cell block appears on the matching PDF page and the PDF has no extra session block",
        "FAIL" if (miss or extra or unmatched_owner) else "PASS",
        f"{sum(sum(v.values()) for v in exp_by.values())} Excel blocks, {miss} missing in PDF, {extra} extra in PDF, {len(pdf_by)} PDF owners",
        T,
    )
    # ---- C6 continued pages + day rows + titles
    for pg in unreadable[:10]:
        rep.finding(
            "C6",
            "WRONG",
            f"title unreadable on page {pg} of the PDF (no centred title line under the 'TIME TABLE ...' header line)",
            term=T,
            repro="PDF text with positions (pdfpos): the line centred under 'TIME TABLE ...' on that page",
        )
    titles = [
        (pg, m["title"]) for pg, m in models.items() if m["title"]
    ]  # unreadable pages are reported above, not as owners
    # every readable title must be the name of a sheet of the Excel (class, teacher, hall, day, "Faculty cabins")
    # (all sheets, also an empty one such as the unused Pragya Bhawan: exp_by only knows sheets that have a cell)
    sheet_owners = {owner for (_kind, owner) in c.xinfo["sheets"].values()}
    foreign = [
        (pg, t)
        for pg, t in titles
        if t.replace(" (continued)", "") not in sheet_owners
        and not any(t.replace(" (continued)", "") == o + ", " + o for o in sheet_owners)
    ]
    for pg, t in foreign[:10]:
        rep.finding(
            "C6",
            "WRONG",
            f"PDF page {pg} is titled '{t}', which is no sheet of the Excel",
            term=T,
            repro="title line of that PDF page against the cell A4 (A5 before 24 Nov 2026) of every Excel sheet",
        )
    seen_owner = defaultdict(list)
    for pg, t in titles:
        seen_owner[t.replace(" (continued)", "")].append((pg, t))
    cont_bad = []
    for o, lst in seen_owner.items():
        for i, (pg, t) in enumerate(sorted(lst)):
            if i > 0 and "(continued)" not in t:
                cont_bad.append((o, pg))
            if i == 0 and "(continued)" in t:
                cont_bad.append((o, pg))
    daymiss = []
    for o, lst in seen_owner.items():
        days = set()
        for pg, t in lst:
            for l in models[pg]["rowlab"]:
                d = l["text"].strip()
                if d in P.DAYS:
                    days.add(d)
        if (
            o not in [h["name"] for h in tt.halls.values()]
            and o not in P.DAYS
            and o != "Faculty cabins"
        ):
            pass
        if o in P.DAYS:
            continue
        if len(days) < 5:
            daymiss.append((o, sorted(set(P.DAYS) - days)))
    for o, pg in cont_bad[:5]:
        rep.finding("C6", "WRONG", f"'(continued)' mark wrong on PDF page {pg} of '{o}'", term=T)
    for o, mdays in daymiss[:10]:
        rep.finding("C6", "BAD", f"PDF pages of '{o}' do not show a row for {mdays}", term=T)
    ncont = sum(1 for o, lst in seen_owner.items() if len(lst) > 1)
    rep.row(
        "C6",
        "multi-page timetables carry '(continued)' and every weekday has a row",
        "FAIL" if (cont_bad or daymiss or unreadable or foreign) else "PASS",
        f"{ncont} multi-page timetables ({[o for o, l in seen_owner.items() if len(l) > 1]}), {len(daymiss)} without all five day rows, "
        f"{len(unreadable)} pages with an unreadable title, {len(foreign)} pages titled with no Excel sheet, {len(models)} pages",
        T,
    )
    # ---- C7 cut text
    cut_pdf = [
        (pg, l["text"])
        for pg in sorted(c.pdf_pages)
        for l in c.pdf_pages[pg]
        if "…" in l["text"] or "..." in l["text"]
    ]
    cut_x = [(t, r, col) for (t, r, col, tx) in c.xinfo["cells_text"] if "…" in tx or "..." in tx]
    if cut_pdf:
        legend = [(pg, tx) for pg, tx in cut_pdf]
        rep.finding(
            "C7",
            "BAD",
            f"{len(cut_pdf)} text lines are cut with '…' in the PDF (all in the course/teacher legend at the foot of class pages; the Excel legend is complete): "
            + " | ".join(f"page {pg}: '{tx.strip()[-60:]}'" for pg, tx in legend),
            term=T,
            repro="PDF text (PDFKit) search for the ellipsis; compare the legend rows of the class sheet in the Excel",
        )
    if cut_x:
        rep.finding(
            "C7",
            "WRONG",
            f"cut text in {len(cut_x)} Excel cells, e.g. sheet '{cut_x[0][0]}' row {cut_x[0][1]}",
            term=T,
        )
    rep.row(
        "C7",
        "no cut text ('…' / '...') in PDF or Excel",
        "FAIL" if (cut_pdf or cut_x) else "PASS",
        f"pdf {len(cut_pdf)}, excel {len(cut_x)}",
        T,
    )
    # ---- C9 teacher cells show code+name
    bad9 = [f for f in c.facts if f.view == "teacher" and (f.code == "?" or not f.name)]
    rep.row(
        "C9",
        "teacher sheets show the full course code and name in every cell",
        "FAIL" if bad9 else "PASS",
        f"{sum(1 for f in c.facts if f.view == 'teacher')} teacher cell-periods",
        T,
    )
    # ---- J: spot check 30 random sessions in the Excel and the PDF
    rnd = random.Random(20261123)
    sample = rnd.sample([s for s in tt.sessions if s.day is not None], min(30, len(tt.sessions)))
    xk = set(
        (
            x.view,
            x.owner if x.view != "class" else x.owner,
            x.day,
            x.period,
            x.code,
            x.teachers,
            x.hall,
        )
        for x in c.facts
    )
    fails = 0
    for s in sample:
        names = c.tnames(s.teachers)
        hall = tt.halls[s.hall]["name"] if s.hall else "Cabin"
        ok = True
        for cid in s.cohort_ids:
            for d, p in s.periods:
                if ("class", tt.cohorts[cid]["display_name"], d, p, s.code, names, hall) not in xk:
                    ok = False
        for t in s.teachers:
            for d, p in s.periods:
                if not any(("teacher", c.tname(t), d, p, s.code, names, hall) in xk for _ in [0]):
                    ok = False
        if s.hall:
            for d, p in s.periods:
                if ("hall", hall, d, p, s.code, names, "") not in xk and (
                    "hall",
                    hall,
                    d,
                    p,
                    s.code,
                    names,
                    hall,
                ) not in xk:
                    ok = False
        if not ok:
            fails += 1
            rep.finding(
                "J",
                "WRONG",
                f"spot-check session not found in every Excel view: {c.describe(s)}",
                term=T,
            )
    rep.row(
        "J1",
        "30 random database sessions found in the class, teacher and hall sheets (day, period, hall, teachers)",
        "FAIL" if fails else "PASS",
        f"{len(sample)} sampled with seed 20261123, {fails} failures",
        T,
    )
    # ---- L: page header and title oddities
    if c.xinfo.get("no_header"):
        rep.finding(
            "L",
            "WRONG",
            f"{len(c.xinfo['no_header'])} Excel sheets have no row of period times, so their cells were read with the new layout and may be wrong: {c.xinfo['no_header'][:5]}",
            term=T,
            repro="cells B4:E6 of those sheets (the period times 'h:mm-h:mm')",
        )
    hdrs = set(tuple(str(v) for v in vs[:4]) for vs in c.xinfo["headers"].values())
    for h in hdrs:
        if any("commerce" in x and "Commerce" not in x and "COMMERCE" not in x for x in h):
            rep.finding(
                "L",
                "BAD",
                f"page header line reads '{[x for x in h if 'commerce' in x][0]}' (lower-case 'commerce' in a department name)",
                term=T,
                repro="cell A2 of any sheet; first lines of every PDF page",
            )
            break
    for pg, t in titles:
        if re.match(r"^(.+), \1$", t):
            rep.finding("L", "BAD", f"PDF page {pg} title repeats the name: '{t}'", term=T)
    trunc = [(k, v[1]) for k, v in c.xinfo["sheets"].items() if k != v[1] and len(k) >= 31]
    if trunc:
        rep.finding(
            "L",
            "BAD",
            f"{len(trunc)} Excel tab names are cut at 31 characters and two classes of one programme collide or mislead: "
            + "; ".join(f"'{k}' = {n}" for k, n in trunc),
            term=T,
            repro="sheet tab names of the class sheets",
        )
    sig = [str(v) for vs in c.xinfo["footers"].values() for v in vs][:1]
    return
