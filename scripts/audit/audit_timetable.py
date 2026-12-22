#!/usr/bin/env python3
"""audit_timetable: independent audit of an exported Saarini timetable (both terms).

Reads ONLY files you pass in: a database COPY (never the live one), the Excel and PDF exports, the
student-group workbooks, the official timetables folder and the syllabus CSV.  It does not import the
`saarini` package, so it does not trust the app's own checker.  Student names, roll numbers, e-mails and
phones are never printed: only counts and anonymous row numbers.

usage:
  python3 audit_timetable.py --db copy.db --version-odd 14 --version-even 10 \
     --xlsx-odd odd.xlsx --xlsx-even even.xlsx --pdf-odd odd.pdf --pdf-even even.pdf \
     --official <official-folder> --syllabus <courses.csv> \
     --students-iii Student-groups-Sem-III.xlsx --students-ii Student-groups-Sem-II.xlsx --out report.txt

Optional: --earlier LABEL=DIR (repeatable): a folder with older Student-groups-Sem-III/II.xlsx to compare student waits with.
Needs: python3 with openpyxl, macOS (the PDF text is read with PDFKit through the small Swift helper pdfpos.swift,
compiled on first use).  Exit code 0 when no WRONG finding, 1 otherwise.
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import audit_db as A  # noqa: E402
import audit_pdf as P  # noqa: E402
import audit_students as S  # noqa: E402
import audit_xlsx as X  # noqa: E402
from audit_core import Ctx, Report, read_syllabus  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True)
    ap.add_argument("--version-odd", type=int, required=True)
    ap.add_argument("--version-even", type=int, required=True)
    ap.add_argument("--xlsx-odd", required=True)
    ap.add_argument("--xlsx-even", required=True)
    ap.add_argument("--pdf-odd", required=True)
    ap.add_argument("--pdf-even", required=True)
    ap.add_argument("--official", required=True, help="folder with the official timetable PDFs and analysis/ csv files")
    ap.add_argument("--syllabus", required=True)
    ap.add_argument("--students-iii", required=True)
    ap.add_argument("--students-ii", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--earlier", action="append", default=[], help="LABEL=DIR with older Student-groups workbooks")
    args = ap.parse_args(argv)

    import chk_hard, chk_print, chk_rules, chk_students, chk_official  # noqa: E402

    rep = Report()
    syl = read_syllabus(args.syllabus)
    ctxs = []
    for term, vid, xl, pdf, stu in (("odd", args.version_odd, args.xlsx_odd, args.pdf_odd, args.students_iii),
                                     ("even", args.version_even, args.xlsx_even, args.pdf_even, args.students_ii)):
        tt = A.load_version(args.db, vid)
        facts, xinfo = X.parse_workbook(xl)
        pages = P.read_lines(pdf)
        students, meta = S.read_students(stu)
        c = Ctx(term=term, tt=tt, facts=facts, xinfo=xinfo, pdf_pages=pages, students=students, student_path=stu,
                official_dir=args.official, syllabus=syl, args=args, xlsx_path=xl, pdf_path=pdf)
        ctxs.append(c)
        rep.fact(f"{term} term: version '{tt.version_name}' (id {vid}) of '{tt.term_name}', {len(tt.sessions)} sessions, "
                 f"{len(facts)} Excel cell-period facts, {len(pages)} PDF pages, {len(students)} student rows")
    for c in ctxs:
        chk_hard.run(c, rep)
        chk_print.run(c, rep)
        chk_rules.run(c, rep)
        chk_students.run(c, rep)
    chk_official.run(ctxs, rep)
    text = rep.render()
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    nwrong = sum(1 for f in rep.findings if f["sev"] == "WRONG")
    print(text)
    return 1 if nwrong else 0


if __name__ == "__main__":
    sys.exit(main())
