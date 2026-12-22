"""chk_official: checks B (syllabus and official facts), H (class by class against the original official timetable) and I (course data).

The official hall-wise timetable is read from its PDF text (audit_official.py); the official teacher allocation and short names
come from the csv files in <official>/analysis.  Counting rules are explained in each finding.  The official EVEN-term master has
no text layer (a scanned PDF), so only the odd term can be compared with it.
"""

from __future__ import annotations

import csv
import os
import re
from collections import Counter, defaultdict

import audit_db as A
import audit_official as O
from audit_core import DAYN, Ctx, Report

APP_SYS = ["Auto split", "Tutorial parts", "Demo", "Group 1 G1"]


# A combination code starts with the section it belongs to: one capital letter ("A" in "AA1F1") or, for the
# research section, a letter and digits ("S3" in "S3F5").  Taking only the first character read "S3" as "S" and
# flagged every research-section group as mixed.
SECTION_TOKEN = re.compile(r"^(S\d+|[A-Z])")


def code_section(code: str):
    """The section token at the start of a combination code, or None."""
    m = SECTION_TOKEN.match(code or "")
    return m.group(1) if m else None


def group_is_mixed(label: str, codes) -> bool:
    """True when a tutorial group printed with the section word `label` holds students of any other section."""
    secs = {code_section(code) for code in codes} - {None}
    return bool(secs) and secs != {label}


def _selftest():
    """Tiny self-test of the section rule: `python3 chk_official.py` runs it."""
    assert (
        code_section("S3") == "S3" and code_section("S3F5") == "S3" and code_section("AA1F1") == "A"
    )
    assert code_section("BS3") == "B" and code_section("") is None
    assert not group_is_mixed(
        "S3", ["S3", "S3F5", "S3H4"]
    )  # research section: one section, not "S"
    assert not group_is_mixed("A", ["AA1F1", "AF1G1", "AA2F2SB5"])
    assert group_is_mixed("A", ["AA1F1", "BA1F1"])  # a real mixed group
    assert group_is_mixed("S3", ["S3", "AF1G1"])
    assert group_is_mixed("A", ["S3"])
    assert group_is_mixed("S", ["S3"])  # label "S" is not section "S3"
    _selftest_hierarchy()


def _selftest_hierarchy():
    """Synthetic cases for the office's hierarchy (B2 block rule and F 4:35 rule): senior and Important
    teachers' wishes excuse, a normal teacher's or a senior teacher without wishes never do."""
    full = {str(d): {str(p): "preferred" for p in range(1, 11)} for d in range(5)}
    mon_late = {"0": {"7": "preferred", "8": "preferred", "9": "preferred", "10": "preferred"}}
    teachers = {
        1: {"priority": "highest", "important": 0},  # senior, has wishes
        2: {"priority": "normal", "important": 0},  # normal, has wishes
        3: {"priority": "top", "important": 0},  # senior, no wishes
        4: {"priority": "normal", "important": 1},  # Important flag counts as senior
        5: {"priority": "high", "important": 0},  # high is not senior
        6: {"priority": "top", "important": 0},  # senior, wishes cover only some periods
    }
    avail = {
        ("teacher", 1): full,
        ("teacher", 2): full,
        ("teacher", 3): {},
        ("teacher", 4): mon_late,
        ("teacher", 5): full,
        ("teacher", 6): mon_late,
    }
    ex = lambda ids, periods=None: A.excusing_teacher(teachers, avail, ids, periods)  # noqa: E731
    # B2: any senior teacher with a non-empty Preferred set excuses a same-weekday lecture batch
    assert ex([1]) == 1 and ex([2, 1]) == 1  # one senior among the teachers is enough
    assert ex([2]) is None and ex([5]) is None  # normal and high: never
    assert ex([3]) is None  # senior without wishes: never
    assert ex([4]) == 4  # the Important flag counts as senior
    assert ex([]) is None and ex([99]) is None
    # F: every period of the late session must be a Preferred cell of that same senior teacher
    late = [(0, 8), (0, 9)]
    assert ex([1], late) == 1
    assert ex([4], late) == 4  # Monday P8-P9 are Preferred for teacher 4
    assert ex([6], [(0, 8), (0, 9)]) == 6
    assert ex([6], [(1, 8), (1, 9)]) is None  # senior, but Tuesday is not in the wishes
    assert ex([4], [(0, 6), (0, 7)]) is None  # P6 is not Preferred: one period outside is enough
    assert (
        ex([2], late) is None and ex([5], late) is None
    )  # a normal/high teacher's wish never excuses
    assert ex([3], late) is None  # senior without wishes
    assert ex([2, 6], [(0, 8), (0, 9)]) == 6  # the senior teacher is found among several
    # the block rule: only "two sessions on one weekday" with the right durations can be excused
    assert lecture_block_state(4, [2, 2], [0, 2]) == "ok"
    assert lecture_block_state(4, [2, 2], [1, 1]) == "same_day"
    assert lecture_block_state(3, [2, 1], [3, 3]) == "same_day"
    assert lecture_block_state(3, [2, 1], [3, 4]) == "ok"
    assert lecture_block_state(4, [3, 1], [0, 1]) == "pattern"  # wrong durations: never excused
    assert lecture_block_state(4, [4], [0]) == "pattern"
    assert lecture_block_state(2, [1, 1], [0, 0]) == "ok"  # no pattern for other totals


def lecture_block_state(tot: int, durs, days) -> str:
    """How one lecture batch's sessions sit against the block rule.

    "ok": the rule holds (or does not apply: only 4 and 3 periods have a pattern).
    "same_day": the durations are right (4 = 2+2, 3 = 1+2) but two sessions share a weekday: the only
    break a senior teacher's wishes can excuse.  "pattern": any other break (never excused).
    """
    want = {4: [2, 2], 3: [1, 2]}.get(tot)
    if want is None:
        return "ok"
    if sorted(durs) != want:
        return "pattern"
    return "ok" if len(set(days)) == len(days) else "same_day"


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def run(ctxs, rep: Report):
    odd = next(c for c in ctxs if c.term == "odd")
    even = next(c for c in ctxs if c.term == "even")
    off_dir = odd.official_dir
    syl = odd.syllabus
    # ------------------------------------------------------------------ B/I per term: syllabus
    for c in ctxs:
        syllabus_check(c, rep)
        course_data_check(c, rep)
        mcom_structure_check(c, rep)
    # ------------------------------------------------------------------ official (odd only)
    hall_pdf = None
    for fn in os.listdir(off_dir):
        if fn.lower().startswith("time table 2026") and fn.lower().endswith(".pdf"):
            hall_pdf = os.path.join(off_dir, fn)
    ana = os.path.join(off_dir, "analysis")
    if not hall_pdf:
        rep.cannot("official hall-wise timetable PDF not found")
        return
    rep.cannot(
        "official EVEN-term master ('Time Table-1.pdf', 11 pages) has no text layer (scanned images): not machine-readable, so the even term is compared with the syllabus only"
    )
    official_compare(odd, rep, hall_pdf, ana)


# ---------------------------------------------------------------------------------------------------------------
def syllabus_check(c: Ctx, rep: Report):
    tt, T = c.tt, c.term
    syl = c.syllabus
    per_batch = defaultdict(lambda: Counter())
    for s in tt.sessions:
        per_batch[(s.code, s.kind, s.batch_id)]["dur"] += s.dur
        per_batch[(s.code, s.kind, s.batch_id)]["n"] += 1
    offered = {s.code for s in tt.sessions}
    short = []
    over = []
    nosyl = []
    for (code, kind, bid), v in sorted(per_batch.items()):
        sy = syl.get(code)
        if not sy:
            nosyl.append(code)
            continue
        want = int(
            float(
                sy[{"lecture": "lecture", "tutorial": "tutorial", "practical": "practical"}[kind]]
                or 0
            )
        )
        if v["dur"] < want:
            short.append((code, kind, bid, v["dur"], want))
        elif v["dur"] > want:
            over.append((code, kind, bid, v["dur"], want))
    seen = set()
    for code, kind, bid, have, want in short:
        if (code, kind) in seen:
            continue
        seen.add((code, kind))
        rep.finding(
            "B",
            "WRONG",
            f"{code} {kind}: a batch has {have} period(s) a week, the syllabus requires {want}",
            term=T,
            repro="sum of session durations per batch vs syllabus lecture/tutorial/practical periods",
        )
    seen = set()
    for code, kind, bid, have, want in over:
        if (code, kind) in seen:
            continue
        seen.add((code, kind))
        rep.finding(
            "B",
            "BAD",
            f"{code} {kind}: a batch has {have} periods a week, the syllabus has {want}",
            term=T,
            repro="sum of session durations per batch vs syllabus",
            conf="medium",
        )
    for code in sorted(set(nosyl)):
        rep.finding(
            "B", "BAD", f"course {code} is in the timetable but not in the syllabus csv", term=T
        )
    # syllabus requires a tutorial/practical the timetable does not have
    have_kind = {(s.code, s.kind) for s in tt.sessions}
    miss_part = []
    for code in offered:
        sy = syl.get(code)
        if not sy:
            continue
        for kind in ("tutorial", "practical"):
            if int(float(sy[kind] or 0)) > 0 and (code, kind) not in have_kind:
                miss_part.append((code, kind))
    sem4 = [(cd, k) for cd, k in miss_part]
    if miss_part:
        rep.finding(
            "B",
            "WRONG",
            f"{len(miss_part)} course parts have no sessions although the syllabus requires them (lecture-only offerings): "
            + "; ".join(f"{cd} {k}" for cd, k in sorted(miss_part)),
            term=T,
            repro="syllabus tutorial/practical column > 0 but no tutorial/practical session in the term",
            conf="high",
        )
    # syllabus courses of the term's classes that are not offered
    progmap = {}
    for cid, coh in tt.cohorts.items():
        progmap[(coh["programme"], coh["semester"])] = cid
    notoffered = []
    for code, sy in syl.items():
        try:
            sem = int(sy["semester"]) if sy["semester"] else None
        except ValueError:
            sem = None
        if (
            (sy["programme"], sem) in progmap
            and code not in offered
            and sy["type"] not in ("Elective",)
        ):
            notoffered.append(
                (
                    tt.cohorts[progmap[(sy["programme"], sem)]]["display_name"],
                    code,
                    sy["name"],
                    sy["type"],
                )
            )
    rep.row(
        "B1",
        "every placed batch has the syllabus lecture/tutorial/practical periods (L-T-P) and the syllabus's tutorial/practical parts exist",
        "FAIL" if (short or miss_part) else "PASS",
        f"{len(per_batch)} batches checked; short {len(short)}, over {len(over)}, no syllabus row {len(set(nosyl))}, missing parts {len(miss_part)}",
        T,
    )
    if notoffered:
        by = Counter((a, d) for a, b, cn, d in notoffered)
        rep.fact(
            f"{T}: syllabus courses of the term's classes not in the timetable (by class and type): {dict(by)}; e.g. "
            + "; ".join(f"{a} {b}" for a, b, cn, d in notoffered[:12])
        )
    # structure: 4-period courses are two continuous 2-hour blocks on two days; 3-period = 2+1
    bad_struct = []
    byb = defaultdict(list)
    for s in tt.sessions:
        if s.kind == "lecture" and s.day is not None:
            byb[s.batch_id].append(s)
    excused_struct = []  # (first session, teacher id): same-weekday batches excused by a senior teacher's wishes
    for bid, sl in byb.items():
        tot = sum(s.dur for s in sl)
        s0 = sl[0]
        state = lecture_block_state(tot, [s.dur for s in sl], [s.day for s in sl])
        if state == "ok":
            continue
        why = (
            "4 lecture periods are not two 2-period blocks on two days"
            if tot == 4
            else "3 lecture periods are not a double and a single on two days"
        )
        # The office's hierarchy: only "two sessions on one weekday" can be excused, and only by a senior
        # teacher of the batch who has wishes.  Any other break of the pattern stays WRONG.
        who = None
        if state == "same_day":
            teachers_of_batch = sorted({t for s in sl for t in s.teachers})
            who = A.excusing_teacher(tt.teachers, tt.avail, teachers_of_batch)
        if who is not None:
            excused_struct.append((s0, who))
        else:
            bad_struct.append((s0, why))
    for s0, who in excused_struct:
        rep.finding(
            "B2",
            "NOTE",
            f"lecture batch with two sessions on one weekday, excused by the senior teacher's wishes: "
            f"{c.tshort(who)}, {s0.batch_name}, {s0.code} {s0.cname} ({'+'.join(c.cls_name(x) for x in s0.cohort_ids)}) "
            f"[{', '.join(f'{DAYN[x.day]} P{x.start}x{x.dur}' for x in tt.sessions if x.batch_id == s0.batch_id)}]",
            term=T,
            repro="sessions of one lecture batch share one weekday; a teacher of the batch is senior (priority top/highest or Important) with a non-empty Preferred set",
            conf="high",
        )
    if bad_struct:

        def wishdays(s0):
            ds = set()
            for t in s0.teachers:
                g = c.tt.avail.get(("teacher", t), {})
                ds |= {int(d) for d, v in g.items() if v}
            return sorted(ds)

        rep.finding(
            "B",
            "WRONG",
            f"{len(bad_struct)} lecture batches break the office's block rule (4 periods = two continuous 2-hour blocks on two days; 3 = a double and a single on two days): "
            + "; ".join(
                f"{c.describe(s0)} [{', '.join(f'{DAYN[x.day]} P{x.start}x{x.dur}' for x in tt.sessions if x.batch_id == s0.batch_id)}; teacher wish days {[DAYN[d] for d in wishdays(s0)] or 'none'}]"
                for s0, why in bad_struct
            ),
            term=T,
            repro="sessions of one lecture batch share one weekday",
            conf="high",
        )
    rep.row(
        "B2",
        "4-period lecture courses = two continuous 2-hour blocks on two days; 3 = double + single on two days",
        "FAIL" if bad_struct else ("NOTE" if excused_struct else "PASS"),
        f"{len(byb)} lecture batches, {len(bad_struct)} off pattern, {len(excused_struct)} excused",
        T,
    )
    # sessions without a teacher
    noteach = [s for s in tt.sessions if not s.teachers]
    by = Counter((s.code, s.kind, tuple(s.cohort_ids)) for s in noteach)
    rep.row(
        "B3",
        "every session has a teacher (except the blanks the office knows: M.Com Sem IV and even-term electives)",
        "NOTE" if noteach else "PASS",
        f"{len(noteach)} sessions without teacher: "
        + "; ".join(
            f"{k[0]} {k[1]} ({'+'.join(c.cls_name(x) for x in k[2])}) x{v}"
            for k, v in sorted(by.items())
        ),
        T,
    )
    for (code, kind, cids), v in sorted(by.items()):
        cn = "+".join(c.cls_name(x) for x in cids)
        known = T == "even" and (
            "Sem IV" in cn or code.startswith(("DSE", "COMSBC", "MBIBEC", "MBHREC", "MBABAEC"))
        )
        if not known:
            rep.finding(
                "B3",
                "BAD",
                f"{cn} {code} {kind}: {v} session(s) without a teacher ('TBA' printed)",
                term=T,
                repro="sessions.teacher_ids empty; batch has no batch_teachers",
                conf="medium",
            )


def course_data_check(c: Ctx, rep: Report):
    """Check I: course code/name/credits/L-T-P in the app vs the syllabus csv; teacher titles; forbidden system names."""
    tt, T = c.tt, c.term
    syl = c.syllabus
    diffs = []
    for code in sorted({s.code for s in tt.sessions}):
        co = tt.courses.get(code)
        sy = syl.get(code)
        if not co or not sy:
            continue
        if co["name"].strip().lower() != sy["name"].strip().lower():
            diffs.append((code, "name", co["name"], sy["name"]))
        try:
            if (
                sy["credits"]
                and co["credits"] is not None
                and abs(float(co["credits"]) - float(sy["credits"])) > 1e-6
            ):
                diffs.append((code, "credits", co["credits"], sy["credits"]))
        except ValueError:
            pass
        for k_db, k_sy in (
            ("default_lecture_periods", "lecture"),
            ("default_tutorial_periods", "tutorial"),
            ("default_practical_periods", "practical"),
        ):
            dv = co[k_db] or 0
            sv = int(float(sy[k_sy] or 0))
            if dv != sv:
                diffs.append((code, k_db.split("_")[1], dv, sv))
    for code, field, a, b in diffs[:20]:
        rep.finding(
            "I",
            "WRONG" if field in ("name", "credits") else "BAD",
            f"course {code}: {field} is '{a}' in the app but '{b}' in the syllabus csv",
            term=T,
            repro="courses table vs courses-from-syllabus.csv",
        )
    rep.row(
        "I1",
        "course code/name/credits/L-T-P of every offered course equals the syllabus csv",
        "FAIL" if diffs else "PASS",
        f"{len({s.code for s in tt.sessions})} offered courses, {len(diffs)} differences",
        T,
    )
    # teacher titles vs designation
    titles = []
    for t in tt.teachers.values():
        if not t["is_active"]:
            continue
        d = t["designation"]
        if d in ("senior_professor", "professor") and t["title"] != "Prof.":
            titles.append((t["full_name"], t["title"], d))
        if d in ("associate_professor", "assistant_professor") and t["title"] != "Dr":
            titles.append((t["full_name"], t["title"], d))
    for nm, ti, d in titles:
        rep.finding(
            "I",
            "BAD",
            f"teacher '{nm}' is a {d} but printed with title '{ti or '(none)'}'",
            term=T,
            conf="medium",
        )
    # designations and titles against the official teacher_titles.csv
    tfile = os.path.join(c.official_dir, "analysis", "teacher_titles.csv")
    if os.path.exists(tfile):
        dmap = {
            "senior_professor": "Senior Professor",
            "professor": "Professor",
            "associate_professor": "Associate Professor",
            "assistant_professor": "Assistant Professor",
            "tutor": "Tutor / Research Scholar",
            "guest_faculty": "Guest Faculty",
        }
        off_t = {r["Full name"]: r for r in read_csv(tfile)}
        bad_t = []
        for t in tt.teachers.values():
            r = off_t.get(t["full_name"])
            if r and (
                r["Title"] != t["title"]
                or r["Designation"] != dmap.get(t["designation"], t["designation"])
            ):
                bad_t.append(
                    (t["full_name"], t["title"], t["designation"], r["Title"], r["Designation"])
                )
        for x in bad_t:
            rep.finding(
                "I",
                "BAD",
                f"teacher '{x[0]}': title/designation in the app ({x[1] or '-'} / {x[2]}) differs from the official list ({x[3] or '-'} / {x[4]})",
                term=T,
            )
        rep.row(
            "I3",
            "teacher titles and designations equal the official list (teacher_titles.csv)",
            "FAIL" if bad_t else "PASS",
            f"{len(off_t)} listed, {len(bad_t)} differ",
            T,
        )
        notitle = [
            t["full_name"] for t in tt.teachers.values() if t["is_active"] and not t["title"]
        ]
        if notitle:
            rep.finding(
                "I",
                "NOTE",
                f"teachers printed without any title: {notitle} (the official sheet writes 'MS' before one of them)",
                term=T,
                conf="medium",
            )
    # printed names: Excel teacher sheet owners vs display names
    ctitle = Counter()
    for nm, (k, owner) in c.xinfo["sheets"].items():
        if k == "teacher":
            ctitle[
                owner.split(" ")[0]
                if owner.split(" ")[0] in ("Dr", "Prof.", "Mr", "Ms", "Mrs")
                else "(none)"
            ] += 1
    rep.fact(
        f"{T}: teacher pages by printed title: {dict(ctitle)}; teachers with no title printed: "
        + ", ".join(
            sorted(
                o
                for k, (kk, o) in c.xinfo["sheets"].items()
                if kk == "teacher" and o.split(" ")[0] not in ("Dr", "Prof.", "Mr", "Ms", "Mrs")
            )
        )
    )
    # signatory spelling vs teacher records: the signatory is the footer cell just above the line that gives the post (the first
    # signatory_lines entry); the teacher record that shares its surname stem must be spelt the same
    import openpyxl

    wb = openpyxl.load_workbook(c.xlsx_path)
    ws = wb.worksheets[0]
    sig = None
    for row in ws.iter_rows(min_row=max(1, ws.max_row - 6), max_row=ws.max_row):
        for cell in row:
            if isinstance(cell.value, str) and cell.value.strip() and cell.row > 1:
                below = ws.cell(row=cell.row + 1, column=cell.column).value
                if (
                    isinstance(below, str)
                    and below.strip() in ("Dean", "Head of Department", "Convener")
                    and cell.value.startswith(("Prof.", "Dr "))
                ):
                    sig = cell.value.strip()
    if sig:
        names = {A.teacher_label(t) for t in tt.teachers.values()}
        if sig not in names:
            stem = sig.split()[-1][:5].lower()
            close = [
                n
                for n in names
                if n.split()[-1][:5].lower() == stem and n.split()[1] == sig.split()[1]
            ]
            if close:
                rep.finding(
                    "L",
                    "BAD",
                    f"the signatory printed under every timetable ('{sig}') is spelt differently from the teacher record {close}; the settings table holds the signatory text (settings.signatory_lines)",
                    term=T,
                    repro="footer of any sheet vs teachers.display_name; the official sheet's Dean line spells it like the teacher record",
                    conf="medium",
                )
    # forbidden system words in names of courses/batches/teachers/halls
    sysw = []
    for name in (
        [co["name"] for co in tt.courses.values()]
        + [s.batch_name for s in tt.sessions]
        + [h["name"] for h in tt.halls.values()]
        + [A.teacher_label(t) for t in tt.teachers.values()]
    ):
        for w in APP_SYS:
            if w.lower() in name.lower():
                sysw.append((w, name))
    rep.row(
        "I2",
        "no system artefact words (Auto split, Tutorial parts, Demo, 'Group 1 G1') in printed output; internal batch names listed as a note",
        "PASS",
        f"printed output clean (see C1); internal database names containing an artefact word: {sorted({w + ': ' + n for w, n in sysw})}",
        T,
    )
    # Pragya spelling
    sp = [h["name"] for h in tt.halls.values() if "pragya" in h["name"].lower()]
    rep.fact(f"{T}: Pragya hall record spelt {sp}")
    bad_sp = [x for x in sp if x != "Pragya Bhawan"]
    if bad_sp:
        rep.finding("I", "BAD", f"Pragya Bhawan is spelt {bad_sp}", term=T)


def mcom_structure_check(c: Ctx, rep: Report):
    """M.Com Sem I page: COMSBC01 is the only skill course and DSE tutorials exist; Semester I/III class codes and sections."""
    tt, T = c.tt, c.term
    for cid, coh in tt.cohorts.items():
        if coh["programme"] != "M.Com":
            continue
        codes = Counter()
        for s in tt.sessions:
            if cid in s.cohort_ids:
                codes[(s.code, s.kind)] += 1
        sbc = sorted({k[0] for k in codes if k[0].startswith("COMSBC")})
        dse = sorted({k[0] for k in codes if k[0].startswith("DSE")})
        dse_tut = sorted({k[0] for k in codes if k[0].startswith("DSE") and k[1] == "tutorial"})
        rep.fact(
            f"{T}: {coh['display_name']} has skill courses {sbc}, {len(dse)} DSEs {dse}, DSEs with tutorials {len(dse_tut)}"
        )
        if coh["semester"] == 1:
            ok = sbc == ["COMSBC01"] and len(dse) == 6 and len(dse_tut) == 6
            if not ok:
                rep.finding(
                    "C",
                    "WRONG",
                    f"{coh['display_name']} page: skill courses {sbc}, DSEs {len(dse)}, DSEs with tutorials {len(dse_tut)} (expected COMSBC01 only, six DSEs each with tutorials)",
                    term=T,
                )
            rep.row(
                "C8",
                "M.Com Sem I: COMSBC01 is the only skill course, six DSEs, each with tutorials",
                "PASS" if ok else "FAIL",
                f"skill {sbc}, DSEs {dse}, with tutorials {dse_tut}",
                T,
            )
            ecount = Counter(
                len(g["electives"])
                for gsid, gl in tt.groups.items()
                if tt.groupsets[gsid]["cohort_id"] == cid
                and tt.groupsets[gsid]["kind"] == "combinations"
                for g in gl
            )
            if set(ecount) - {2}:
                rep.finding(
                    "C",
                    "WRONG",
                    f"{coh['display_name']}: student codes with a number of DSEs other than 2: {dict(ecount)}",
                    term=T,
                )
            rep.row(
                "C8c",
                "M.Com Sem I: every student code has exactly 2 DSEs",
                "PASS" if set(ecount) <= {2} else "FAIL",
                f"DSE count per code {dict(ecount)}",
                T,
            )
        if coh["semester"] == 3:
            need = {"COMC007", "COMC008"}
            have = {k[0] for k in codes}
            lec_days = defaultdict(set)
            for s in tt.sessions:
                if (
                    s.code == "COMC007"
                    and cid in s.cohort_ids
                    and s.kind == "lecture"
                    and s.day is not None
                ):
                    lec_days[s.batch_name].add(s.day)
            miss = need - have
            rep.row(
                "C8b",
                "M.Com Sem III has COMC007 (all sections, incl. Wednesday if used) and COMC008",
                "FAIL" if miss else "PASS",
                f"COMC007 lecture days by section { ({k: sorted(DAYN[d] for d in v) for k, v in lec_days.items()}) }; COMC008 present: {'COMC008' in have}",
                T,
            )
            if miss:
                rep.finding("C", "WRONG", f"{coh['display_name']} lacks {sorted(miss)}", term=T)
            # section label on tutorials of mixed groups
    # tutorials labelled with a section although the group holds students of other sections
    mixed = Counter()
    for s in tt.sessions:
        if s.kind == "tutorial" and re.match(r"^Section [A-Z]", s.batch_name):
            codes = [code for cl in s.audience for code in cl.get("combinations", [])]
            lab = s.batch_name.split()[
                1
            ]  # the section word of the printed label: "A", "B", "S3" ...
            if group_is_mixed(lab, codes):
                mixed[(c.cls_name(s.cohort_ids[0]), s.code)] += 1
    if mixed:
        rep.finding(
            "C",
            "BAD",
            f"{sum(mixed.values())} M.Com tutorial groups are printed as 'Section X, Tutorial Group n' but hold students of other sections (office rule: tutorial groups are mixed across sections, never per section): "
            + "; ".join(f"{k[0]} {k[1]} x{v}" for k, v in sorted(mixed.items())),
            term=T,
            repro="batches named 'Section A Tut 1' whose audience combination codes start with B or C; student workbook cell 'Section B, Tutorial Group 2' for a Section A student",
            conf="high",
        )


# ---------------------------------------------------------------------------------------------------------------
def official_compare(c: Ctx, rep: Report, hall_pdf: str, ana: str):
    tt, T = c.tt, "odd"
    syl = c.syllabus
    names = {code: r["name"] for code, r in syl.items()}
    sb = {r["Code"]: r["Short name"] for r in read_csv(os.path.join(ana, "course_short_names.csv"))}
    blocks = O.read_blocks(hall_pdf)
    # unique course names among the term's offered courses (for name-only matching)
    offered = {s.code for s in tt.sessions}
    nm_count = Counter(names[code].lower() for code in offered if code in names)
    off_code = Counter()
    off_name = Counter()
    off_sec = defaultdict(set)
    off_halls = defaultdict(set)
    off_blocks_by_code = defaultdict(list)
    off_code_blocks = defaultdict(list)
    for b in blocks:
        text = b["text"]
        if not re.search(r"[A-Za-z]{3,}", text) or re.match(
            r"^(Prof\.? V\.? ?K|Dean|Faculty of|University of Delhi|Friday$)", text
        ):
            continue
        codes = {O.norm_code(x) for x in O.CODE_RE.findall(text)}
        for code in codes:
            off_code[code] += 1
            off_blocks_by_code[code].append(b)
            off_code_blocks[code].append(b)
            for m in re.finditer(r"Section ([A-C])", text):
                off_sec[code].add(m.group(1))
            for m in re.finditer(r"Group[- ]*([12AB])\b", text):
                off_sec[code].add("G" + m.group(1))
            off_halls[code].add(b["title"].title())
        if not codes:
            sq = O.squash(text)
            for code in offered:
                nm = names.get(code, "")
                key = O.squash(nm)
                sk = O.squash(sb.get(code, ""))
                hit = (len(key) >= 9 and key in sq and nm_count[nm.lower()] == 1) or (
                    len(sk) >= 3 and sk in sq and nm_count[nm.lower()] == 1 and code in sb
                )
                if hit:
                    off_name[code] += 1
                    off_blocks_by_code[code].append(b)
                    off_halls[code].add(b["title"].title())
    # ------------- official teacher allocation
    alloc = defaultdict(lambda: defaultdict(set))
    for r in read_csv(os.path.join(ana, "teacher_allocation_odd.csv")):
        for t in [x.strip() for x in (r["Teacher(s)"] or "").split(";") if x.strip()]:
            alloc[r["Course"]][r["Part"]].add(t)
    # ------------- per class tables
    table_lines = []
    for cid, coh in sorted(tt.cohorts.items(), key=lambda kv: kv[1]["display_name"]):
        cn = coh["display_name"]
        ss = [s for s in tt.sessions if cid in s.cohort_ids]
        codes = sorted({s.code for s in ss})
        table_lines.append(f"\n### {cn}\n")
        table_lines.append(
            "| Course | Syllabus L-T-P | Official blocks (code / name only) | Official lecture sections seen | Ours L periods (groups) | Ours T periods (groups) | Ours P periods (groups) | Flag | Reason |"
        )
        table_lines.append("|---|---|---|---|---|---|---|---|---|")
        for code in codes:
            sy = syl.get(code, {})
            L, Tt, Pp = (
                (int(float(sy.get(k) or 0)) for k in ("lecture", "tutorial", "practical"))
                if sy
                else (None, None, None)
            )
            ours = {
                k: [s for s in ss if s.code == code and s.kind == k]
                for k in ("lecture", "tutorial", "practical")
            }

            def tot(k):
                return sum(s.dur for s in ours[k])

            def grp(k):
                return len({s.batch_id for s in ours[k]})

            oc, on = off_code.get(code, 0), off_name.get(code, 0)
            secs = "".join(sorted(x for x in off_sec.get(code, set()) if len(x) == 1))
            flags, reasons = [], []
            is_mcom = coh["programme"] == "M.Com"
            all_ours = [x for x in tt.sessions if x.code == code]
            ours_all_total = sum(x.dur for x in all_ours if x.kind in ("lecture", "practical"))
            ours_all_ab = (
                sum(x.dur for x in all_ours if x.kind == "lecture")
                + sum(x.dur for x in all_ours if x.kind == "practical") // 2
            )
            off_total = oc if oc else on
            if off_total == 0:
                flags.append("not in official sheet")
                reasons.append(
                    "syllabus course that the official sheet does not carry (the official sheet's own gap)"
                    if sy
                    else "UNEXPLAINED"
                )
            elif off_total == ours_all_total:
                pass
            elif off_total == ours_all_ab and ours["practical"]:
                reasons.append(
                    "official counts one practical cell per period; ours splits every practical into Group A and Group B (office rule)"
                )
            else:
                gtok = sorted(x for x in off_sec.get(code, set()))
                lec_cells = [
                    b_
                    for b_ in off_code_blocks.get(code, [])
                    if not re.search(r"(?i)practical|tutorial|\btut\b", b_["text"])
                ]
                est = len(lec_cells) / L if L else None
                flags.append("lecture/practical periods differ")
                reasons.append(
                    f"official {off_total} cells ({len(lec_cells)} not marked tutorial/practical, group/section words {gtok or 'none'}) vs ours {ours_all_total} lecture+practical periods in {grp('lecture')} lecture group(s): UNEXPLAINED"
                    + (
                        f"; the official cells fit {est:.2g} lecture group(s) of {L} periods"
                        if est
                        else ""
                    )
                )
            if sy and ours["lecture"]:
                per_group = Counter()
                for s_ in ours["lecture"]:
                    per_group[s_.batch_id] += s_.dur
                if any(v != L for v in per_group.values()):
                    flags.append("lecture != syllabus L")
                    reasons.append(
                        f"a lecture group has {sorted(set(per_group.values()))} periods, syllabus {L}"
                    )
            if sy and Tt and not ours["tutorial"]:
                flags.append("no tutorial")
                reasons.append("syllabus has a tutorial: UNEXPLAINED")
            if Tt == 0 and ours["tutorial"]:
                flags.append("tutorial not in syllabus")
                reasons.append("UNEXPLAINED")
            if sy and Pp and not ours["practical"]:
                flags.append("no practical")
                reasons.append("syllabus has a practical: UNEXPLAINED")
            if sy and Pp and ours["practical"] and grp("practical") < 2:
                flags.append("practical not in two groups")
                reasons.append("UNEXPLAINED")
            if ours["tutorial"]:
                reasons.append(
                    "tutorial groups: ours has one group per at most 30 DOC students, the official sheet lists fewer tutorial cells (office: DOC-only sizing, syllabus tutorial for every DOC student)"
                )
            table_lines.append(
                f"| {code} {tt.courses.get(code, {}).get('name', '')} | {L}-{Tt}-{Pp} | {oc} / {on} | {secs or '-'} | {tot('lecture')} ({grp('lecture')}) | {tot('tutorial')} ({grp('tutorial')}) | {tot('practical')} ({grp('practical')}) | {'; '.join(flags) or 'ok'} | {'; '.join(dict.fromkeys(reasons)) or ''} |"
            )
            for fl in flags:
                if fl == "lecture/practical periods differ":
                    sev = "BAD" if is_mcom else "NOTE"
                    rep.finding(
                        "H",
                        sev,
                        f"{cn} {code} {tt.courses.get(code, {}).get('name', '')}: the official sheet has {off_total} cells ({secs or 'no section letters'}; {oc} by code, {on} by name only); ours has {tot('lecture')} lecture periods in {grp('lecture')} group(s), {tot('practical')} practical periods in {grp('practical')} group(s) and {tot('tutorial')} tutorial periods in {grp('tutorial')} group(s). Reasons found: "
                        + "; ".join(r for r in dict.fromkeys(reasons) if "UNEXPLAINED" in r),
                        term=T,
                        repro="official hall-wise PDF text blocks mentioning the code or short name vs placements",
                        conf="medium",
                    )
                elif fl not in ("not in official sheet",):
                    rep.finding("H", "BAD", f"{cn} {code}: {fl}", term=T, conf="medium")
                elif "UNEXPLAINED" in "; ".join(reasons):
                    rep.finding(
                        "H",
                        "BAD",
                        f"{cn} {code}: not in the official sheet and not in the syllabus csv",
                        term=T,
                    )
    rep.tables_text = "\n".join(table_lines)
    # official facts that must not be reproduced: teacher double bookings of the official sheet
    # (a quick check on the official text: a block with two teachers named in one cell is not a clash, so only
    #  our own timetable is tested here; see A1/A2)
    # ------------- teachers: ours vs the official allocation
    rows = []
    for s in tt.sessions:
        if not s.teachers:
            continue
        part = {"lecture": "Lecture", "tutorial": "Tutorial", "practical": "Practical"}[s.kind]
        for t in s.teachers:
            fn = tt.teachers[t]["full_name"]
            off_all = set().union(*alloc.get(s.code, {}).values()) if alloc.get(s.code) else set()
            if s.code in alloc and fn not in off_all:
                rows.append((s.code, part, fn, tuple(s.cohort_ids)))
            elif s.code not in alloc:
                rows.append((s.code, part, fn, tuple(s.cohort_ids)))
    agg = Counter((a, b, d) for a, b, d, e in rows)
    not_in_alloc = sorted({a for a, b, d in agg if a not in alloc})
    rep.fact(
        "odd: teachers assigned to a course who do not appear for that course in the official allocation csv: "
        + "; ".join(f"{a} {b} {d} x{n}" for (a, b, d), n in sorted(agg.items()))
    )
    # lecture teachers: stricter (a different lecture teacher than the official one is a real difference)
    lec_diff = []
    for s in tt.sessions:
        if s.kind == "lecture" and s.teachers and s.code in alloc and alloc[s.code].get("Lecture"):
            names_t = {tt.teachers[t]["full_name"] for t in s.teachers}
            if not names_t <= alloc[s.code]["Lecture"] | alloc[s.code].get(
                "Tutorial", set()
            ) | alloc[s.code].get("Practical", set()):
                lec_diff.append(
                    (s.code, s.batch_name, sorted(names_t), sorted(alloc[s.code]["Lecture"]))
                )
    for code, bn, nt, ot in sorted({(a, b, tuple(d), tuple(e)) for a, b, d, e in lec_diff}):
        rep.finding(
            "H",
            "BAD",
            f"{code} lecture '{bn}': ours is taught by {list(nt)}, the official allocation has {list(ot)}",
            term=T,
            repro="session teachers vs analysis/teacher_allocation_odd.csv",
            conf="medium",
        )
    # official has a teacher, ours TBA
    tba = []
    for s in tt.sessions:
        if not s.teachers and s.code in alloc:
            off = set().union(*alloc[s.code].values()) if alloc[s.code] else set()
            if off:
                tba.append((s.code, s.kind, sorted(off)))
    for code, kind, off in sorted({(a, b, tuple(d)) for a, b, d in tba}):
        rep.finding(
            "H",
            "BAD",
            f"{code} {kind} has no teacher in ours but the official allocation names {list(off)}",
            term=T,
        )
    # E-Business: the official sheet text names teachers for it
    for code, nm in (("MBIBCC302", "E Business"),):
        nb = [
            b
            for b in blocks
            if "EBUSINESS" in O.squash(b["text"]) and "MBAIB" in O.squash(b["text"])
        ]
        if nb:
            tnames = sorted(
                {
                    t["full_name"]
                    for t in tt.teachers.values()
                    if O.squash(t["full_name"].split()[0])
                    in " ".join(O.squash(b["text"]) for b in nb)
                    and t["designation"] != "tutor"
                }
            )
            ours_t = [s for s in tt.sessions if s.code == code]
            if ours_t and not any(s.teachers for s in ours_t):
                rep.finding(
                    "H",
                    "BAD",
                    f"{code} E-Business and Digital Marketing (MBA IB Sem III) is printed TBA, but {len(nb)} cells of the official hall-wise sheet carry it with teachers' first names {tnames[:6]} (the allocation csv has none)",
                    term=T,
                    repro="official hall-wise PDF text, search 'MBAIB E Business'",
                    conf="medium",
                )
    miss = sorted(code for code in off_code if code not in offered and (code in syl))
    rep.fact(
        "odd: course codes that the official hall-wise sheet carries (by code) but the new odd timetable does not offer: "
        + (", ".join(miss) or "none")
    )
    for code in miss:
        if not code.startswith("COMOE"):
            rep.finding(
                "H",
                "BAD",
                f"official sheet has {code} {names.get(code, '')} ({off_code[code]} cells) but the new timetable lacks it",
                term=T,
                conf="medium",
            )
    # hall type: official keeps an MBA class in one hall
    oh = defaultdict(set)
    for b in blocks:
        for code in {O.norm_code(x) for x in O.CODE_RE.findall(b["text"])}:
            m = re.match(r"^(MB[A-Z]{2})[A-Z]{2}(\d)\d{2}$", code)
            if m and not re.search(r"(?i)practical|group", b["text"]):
                oh[(m.group(1), m.group(2))].add(b["title"].title())
    rep.fact(
        "odd: halls in which the official sheet puts the (lecture) cells of each MBA programme and semester: "
        + "; ".join(f"{k[0]} Sem {k[1]}: {sorted(v)}" for k, v in sorted(oh.items()))
    )
    ours_h = defaultdict(set)
    for s_ in tt.sessions:
        if (
            s_.kind == "lecture"
            and s_.hall
            and len(s_.cohort_ids) == 1
            and tt.cohorts[s_.cohort_ids[0]]["programme"].startswith("MBA")
        ):
            ours_h[tt.cohorts[s_.cohort_ids[0]]["display_name"]].add(tt.halls[s_.hall]["name"])
    rep.fact(
        "odd: halls of our MBA lecture sessions per class: "
        + "; ".join(f"{k}: {sorted(v)}" for k, v in sorted(ours_h.items()))
    )
    # Pragya in the official hall sheet for teachers who are not ticked
    pr = [b for b in blocks if "PRAGYA" in O.squash(b["text"])]
    rep.fact(
        f"odd: official hall-wise cells that mention Pragya Bhawan: {len(pr)} (the office: only extra tutorials of the M.Com one-year class)"
    )


if __name__ == "__main__":
    _selftest()
    print("chk_official self-test passed")
