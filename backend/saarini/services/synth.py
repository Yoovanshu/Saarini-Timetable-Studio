"""Synthetic department data (spec 17.3) as a setup workbook. Names are obviously fake
("Dr Demo 017", "Demo Course 3.4"); nothing here is real data.

Depends on: domain.combos (codes), io.workbook (sheet format). Scales:
  tiny   one MBA class, three halls (tests and quick demos)
  small  four classes including one M.Com class with electives
  dept   the department shape: 6 MBA classes, M.Com Sem I and III (3 sections each, ~30 and
         ~70 combinations, a research track, ~40 tutorial batches, two split electives),
         M.Com 1-year, Ph.D., 14 halls in two buildings, ~110 teachers (30% guests with
         limited days, 10% seniors with fixed times, 30% with preferences), ~80% hall use
  tight  the same shape at ~95% hall use
  mcom   the M.Com shape: the 2-year Year 1 and X year (A, B, C and a research section S3), the
         1-year X year sitting in the same lectures, tracks, 10 X-year electives, 6 Year 1
         electives, six MBA-like classes with lectures only, 12 main and 2 annexe halls. Course
         plan and teacher allocation rows come with it, so tutorials and practicals are grouped
         automatically on import.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from saarini.domain.combos import make_code

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri"]


@dataclass
class Dataset:
    sheets: dict[str, list[list[str]]] = field(default_factory=dict)

    def add(self, entity: str, row: list[object]) -> None:
        self.sheets.setdefault(entity, []).append(["" if v is None else str(v) for v in row])

    def ordered(self) -> list[tuple[str, list[list[str]]]]:
        from saarini.io.workbook import ORDER

        return [(e, self.sheets[e]) for e in ORDER if e in self.sheets]


@dataclass
class TeacherPool:
    rng: random.Random
    ds: Dataset
    names: list[str] = field(default_factory=list)
    load: Counter[str] = field(default_factory=Counter)
    guests: set[str] = field(default_factory=set)
    seniors: set[str] = field(default_factory=set)

    def create(self, n: int) -> None:
        for i in range(1, n + 1):
            name = f"Demo {i:03d}"
            r = self.rng.random()
            if r < 0.30:
                designation, affiliation = "Guest Faculty", "Guest"
                self.guests.add(name)
            elif r < 0.40:
                designation, affiliation = "Professor", "Department"
                self.seniors.add(name)
            elif r < 0.65:
                designation, affiliation = "Associate Professor", "Department"
            else:
                designation, affiliation = "Assistant Professor", "Department"
            limit = 8 if name in self.guests else 14
            self.ds.add(
                "teachers",
                ["Dr", name, "", designation, "", affiliation, "", "", limit, "", "", "Yes", ""],
            )
            self.names.append(name)

    def pick(self, periods: int, guest_ok: bool = True) -> str:
        pool = [n for n in self.names if guest_ok or n not in self.guests]
        best = min(
            pool,
            key=lambda n: (
                self.load[n] + periods > (8 if n in self.guests else 14),
                self.load[n],
                self.rng.random(),
            ),
        )
        self.load[best] += periods
        return best

    def availability(self) -> None:
        for name in self.names:
            full = f"Dr {name}"
            if name in self.guests:
                days = self.rng.sample(range(5), 2)  # comes only on 3 days
                for d in days:
                    self.ds.add("teacher_availability", [full, DAYS[d], "P1-P10", "Unavailable"])
            elif self.rng.random() < 0.43:  # ~30% of all teachers have preferences
                kind = self.rng.choice(["late", "early", "friday"])
                if kind == "late":
                    self.ds.add(
                        "teacher_availability", [full, self.rng.choice(DAYS), "P9-P10", "Avoid"]
                    )
                    self.ds.add(
                        "teacher_availability", [full, self.rng.choice(DAYS), "P1-P2", "Preferred"]
                    )
                elif kind == "early":
                    self.ds.add(
                        "teacher_availability", [full, self.rng.choice(DAYS), "P1", "Avoid"]
                    )
                else:
                    self.ds.add("teacher_availability", [full, "Friday", "P7-P10", "Avoid"])


# Students per section (A, B, C and the research section S3), and the MBA classes (juniors, seniors)
SMALL_MCOM: dict[str, Any] = {
    "y1": (90, 90, 90),
    "x2": (96, 96, 96, 12),
    "x1": (38, 38, 38, 6),
    "mba": {"DMBA-IB": (55, 55), "DMBA-BA": (55, 55), "DMBA-HR": (55, 55)},
    "mba_courses": 6,
    "teachers": 60,
    "main_halls": [180] * 3 + [100] * 3 + [60] * 6,
    "annexe_halls": [180, 180],
}
# A whole department as the office described it: M.Com about 400 juniors, about 400 in the X year
# of the 2-year course and about 125 in the 1-year course; MBA BA 50 + 50, IB 80 + 80, HR 90 + 90;
# the faculty page lists 37 teachers, plus guests and tutors.
CAMPUS: dict[str, Any] = {
    "y1": (133, 133, 134),
    "x2": (130, 130, 130, 10),
    "x1": (40, 40, 40, 5),
    "mba": {"DMBA-IB": (80, 80), "DMBA-BA": (50, 50), "DMBA-HR": (90, 90)},
    "mba_courses": 7,
    "teachers": 55,
    # the annexe halls are small: only tutorials (up to 30 students) fit, so lectures stay in the
    # main building as they do for real
    "main_halls": [180] * 4 + [100] * 4 + [60] * 8,
    "annexe_halls": [40] * 6,
}


class Builder:
    def __init__(
        self,
        scale: str,
        seed: int,
        sbc_choice: bool = False,
        even: bool = False,
        campus: bool = False,
        x_electives: int = 10,
        y_electives: int = 6,
        no_mba: bool = False,
    ) -> None:
        self.rng = random.Random(seed)
        self.x_electives = max(5, min(10, x_electives))  # electives offered in the X year
        self.y_electives = max(4, min(6, y_electives))  # electives offered in Year 1
        self.no_mba = no_mba  # leave the MBA classes to the caller (programmes are still made)
        self.scale = scale
        self.sbc_choice = sbc_choice
        self.even = even  # an even term: Semesters II and IV (and the 1-year course's Semester II)
        self.sizes = CAMPUS if campus else SMALL_MCOM
        self.ds = Dataset()
        self.course_no = 0
        self.teachers = TeacherPool(self.rng, self.ds)
        self.pins_used: set[tuple[int, int]] = set()

    # ---------------------------------------------------------------- basics
    def halls(self, specs: list[tuple[str, str, int]]) -> None:
        for i, (name, building, cap) in enumerate(specs):
            feats = "Projector" + ("; Computer lab" if i in (2, 5) else "")
            self.ds.add("halls", [name, f"H{i + 1}", building, cap, "", feats, "Yes", ""])

    def course(
        self,
        code: str,
        name: str,
        ctype: str,
        prog: str,
        sem: int,
        lec: int,
        prac: int = 0,
        feats: str = "",
    ) -> str:
        self.ds.add(
            "courses", [code, name, "", ctype, prog, sem, 4, lec, "", prac or "", "", feats, ""]
        )
        return code

    def offering(
        self,
        prog: str,
        sem: int,
        course: str,
        audience: str,
        component: str,
        batch: str,
        teacher: str,
        periods: int,
        pattern: str = "",
        pin: str = "",
        feats: str = "",
    ) -> None:
        self.ds.add(
            "offerings",
            [
                prog,
                sem,
                course,
                audience,
                component,
                batch,
                teacher,
                periods,
                pattern,
                "",
                feats,
                "",
                pin,
                "",
            ],
        )

    def senior_pin(self, teacher: str, duration: int) -> str:
        if teacher.replace("Dr ", "") not in self.teachers.seniors or self.rng.random() > 0.5:
            return ""
        for _ in range(20):
            d, p = (
                self.rng.randrange(5),
                self.rng.choice([1, 3, 5] if duration == 2 else [1, 2, 3, 5, 6]),
            )
            if (d, p) not in self.pins_used:
                self.pins_used.add((d, p))
                return f"{DAY_SHORT[d]} P{p}" + (f"-P{p + 1}" if duration == 2 else "")
        return ""

    # ---------------------------------------------------------------- MBA
    def mba(
        self, prog: str, sem: int, n_courses: int, strength: int, window: tuple[int, int]
    ) -> None:
        self.ds.add("classes", [prog, sem, strength, "", window[0], window[1], "Prefer", ""])
        g1 = strength // 2
        self.ds.add("groups", [prog, sem, "Practical groups", "Practical", "", "G1", g1])
        self.ds.add("groups", [prog, sem, "Practical groups", "Practical", "", "G2", strength - g1])
        for i in range(1, n_courses + 1):
            self.course_no += 1
            practical = i % 2 == 0
            lec = 3 if practical else 4
            code = self.course(
                f"DC {prog[-2:]}{sem}.{i}",
                f"Demo Course {sem}.{self.course_no}",
                "Core",
                prog,
                sem,
                lec,
                2 if practical else 0,
                "Computer lab" if practical and i % 4 == 0 else "",
            )
            t = f"Dr {self.teachers.pick(lec + (4 if practical else 0), guest_ok=not practical)}"
            self.offering(prog, sem, code, "All", "Lecture", "", t, lec, "", self.senior_pin(t, 2))
            if practical:
                feats = "Computer lab" if i % 4 == 0 else ""
                self.offering(prog, sem, code, "Group G1", "Practical", "G1", t, 2, "", "", feats)
                self.offering(prog, sem, code, "Group G2", "Practical", "G2", t, 2, "", "", feats)

    # ---------------------------------------------------------------- M.Com
    def mcom(
        self,
        prog: str,
        sem: int,
        sections: list[tuple[str, int]],
        n_core: int,
        options: list[str],
        pick: int,
        tutorials: int = 0,
        track: int = 0,
        split_popular: int = 0,
        window: tuple[int, int] = (3, 10),
    ) -> None:
        self.ds.add(
            "classes",
            [
                prog,
                sem,
                "",
                ", ".join(f"{s}:{n}" for s, n in sections),
                window[0],
                window[1],
                "Prefer",
                "",
            ],
        )
        weights = [1.0 / (1 + i * 0.35) for i in range(len(options))]
        n_popular = 26 if pick >= 3 else 10  # distinct combinations per section (spec 17.3)
        for key in options:
            self.course_no += 1
            self.course(
                f"EL {prog[-1]}{sem}{key}",
                f"Demo Elective {key} ({prog} {sem})",
                "Elective",
                prog,
                sem,
                3,
            )
            self.ds.add("elective_options", [prog, sem, key, f"EL {prog[-1]}{sem}{key}"])
        combos: Counter[tuple[str, tuple[str, ...]]] = Counter()
        for sec, n in sections:
            menu: list[tuple[str, ...]] = []
            for _ in range(n_popular * 4):
                chosen: list[str] = []
                while len(chosen) < pick:
                    k = self.rng.choices(options, weights)[0]
                    if k not in chosen:
                        chosen.append(k)
                c = tuple(sorted(chosen, key=options.index))
                if c not in menu:
                    menu.append(c)
                if len(menu) == n_popular:
                    break
            zipf = [1.0 / (1 + i * 0.25) for i in range(len(menu))]
            for _ in range(n):
                combos[(sec, self.rng.choices(menu, zipf)[0])] += 1
        for (sec, el), n in sorted(combos.items()):
            self.ds.add(
                "combinations",
                [prog, sem, sec, make_code(sec, list(el), options), "; ".join(el), n],
            )
        if track:
            self.ds.add("groups", [prog, sem, "Track", "Track", "", "Research Track", track])
            total = sum(n for _, n in sections)
            self.ds.add("groups", [prog, sem, "Track", "Track", "", "Main track", total - track])
        cores = []
        core_periods = 4 if self.scale in ("dept", "tight") else 3
        for i in range(1, n_core + 1):
            self.course_no += 1
            code = self.course(
                f"DC {prog[-1]}{sem}.{i}",
                f"Demo Course {sem}.{self.course_no}",
                "Core",
                prog,
                sem,
                core_periods,
            )
            cores.append(code)
            for sec, _ in sections:
                t = f"Dr {self.teachers.pick(core_periods)}"
                self.offering(
                    prog,
                    sem,
                    code,
                    f"Section {sec}",
                    "Lecture",
                    f"Section {sec}",
                    t,
                    core_periods,
                    "",
                    self.senior_pin(t, 2),
                )
        popularity = Counter(k for (_, el), n in combos.items() for k in el for _ in range(n))
        popular = [k for k, _ in popularity.most_common(split_popular)]
        secs = [s for s, _ in sections]
        elective_periods = 4 if self.scale in ("dept", "tight") else 3
        for key in options:
            code = f"EL {prog[-1]}{sem}{key}"
            if key in popular:
                half = len(secs) // 2 or 1
                for gi, part in enumerate((secs[:half], secs[half:]), start=1):
                    if not part:
                        continue
                    aud = (
                        ("Section " if len(part) == 1 else "Sections ")
                        + "+".join(part)
                        + f", Elective {key}"
                    )
                    self.offering(
                        prog,
                        sem,
                        code,
                        aud,
                        "Lecture",
                        f"Group {gi}",
                        f"Dr {self.teachers.pick(elective_periods)}",
                        elective_periods,
                    )
            else:
                self.offering(
                    prog,
                    sem,
                    code,
                    f"Elective {key}",
                    "Lecture",
                    "",
                    f"Dr {self.teachers.pick(elective_periods)}",
                    elective_periods,
                )
        if track:
            self.course_no += 1
            code = self.course(
                f"DR {prog[-1]}{sem}", "Demo Research Methods", "Research", prog, sem, 2
            )
            self.offering(
                prog,
                sem,
                code,
                "Group Research Track",
                "Lecture",
                "",
                f"Dr {self.teachers.pick(2, guest_ok=False)}",
                2,
            )
        if tutorials:
            self._tutorials(prog, sem, cores, combos, options, tutorials)

    def _tutorials(
        self, prog: str, sem: int, cores: list[str], combos: Counter, options: list[str], total: int
    ) -> None:
        """Pack combinations that share electives into tutorial batches of up to ~18 students."""
        items = sorted(
            ((make_code(sec, list(el), options), set(el), n) for (sec, el), n in combos.items()),
            key=lambda x: sorted(x[1]),
        )
        per_course = max(1, total // len(cores))
        for course in cores:
            batches: list[list[tuple[str, int]]] = []
            current: list[tuple[str, int]] = []
            size = 0
            cap = max(8, sum(n for *_, n in items) // per_course + 1)
            for code, _, n in items:
                if current and size + n > cap:
                    batches.append(current)
                    current, size = [], 0
                current.append((code, n))
                size += n
            if current:
                batches.append(current)
            for bi, b in enumerate(batches, start=1):
                aud = "Combos: " + "; ".join(code for code, _ in b)
                self.offering(
                    prog,
                    sem,
                    course,
                    aud,
                    "Tutorial",
                    f"Tut {bi}",
                    f"Dr {self.teachers.pick(1)}",
                    1,
                )

    def phd(self) -> None:
        self.ds.add("classes", ["DPHD", 1, 12, "", 9, 10, "Prefer", ""])
        for i in range(1, 4):
            self.course_no += 1
            code = self.course(f"DP 1.{i}", f"Demo Doctoral Seminar {i}", "Research", "DPHD", 1, 2)
            self.offering(
                "DPHD",
                1,
                code,
                "All",
                "Lecture",
                "",
                f"Dr {self.teachers.pick(2, guest_ok=False)}",
                2,
            )

    # ---------------------------------------------------------------- scales
    # ---------------------------------------------------------------- M.Com scale
    def build_mcom(self) -> Dataset:
        ds = self.ds
        jun, sen = (2, 4) if self.even else (1, 3)  # Year 1 and X year of the 2-year course
        one = sen - 2  # the 1-year course sits with the X year (its Sem I with Sem III)
        roman = {1: "I", 2: "II", 3: "III", 4: "IV"}
        y_name, x_name = f"DMCOM2 Sem {roman[jun]}", f"DMCOM2 Sem {roman[sen]}"
        o_name = f"DMCOM1 Sem {roman[one]}"
        sz = self.sizes
        y_sec = ", ".join(f"{s}:{n}" for s, n in zip("ABC", sz["y1"], strict=True))
        x_sec = ", ".join(f"{s}:{n}" for s, n in zip(("A", "B", "C", "S3"), sz["x2"], strict=True))
        o_sec = ", ".join(f"{s}:{n}" for s, n in zip(("A", "B", "C", "S3"), sz["x1"], strict=True))
        for name, code, level, dur in (
            ("Demo MBA (International Business)", "DMBA-IB", "PG", 4),
            ("Demo MBA (Business Analytics)", "DMBA-BA", "PG", 4),
            ("Demo MBA (Human Resources)", "DMBA-HR", "PG", 4),
            ("Demo M.Com (2-year)", "DMCOM2", "PG", 4),
            ("Demo M.Com (1-year)", "DMCOM1", "PG", 2),
        ):
            ds.add("programmes", [name, code, level, dur, "", "Yes" if "COM" in code else "No"])
        main = [(f"Hall {i}", "Main building", c) for i, c in enumerate(sz["main_halls"], 1)]
        annexe = [(f"Annexe {i}", "Annexe", c) for i, c in enumerate(sz["annexe_halls"], 1)]
        self.halls([*main, *annexe])
        self.teachers.create(sz["teachers"])
        for prog in () if self.no_mba else ("DMBA-IB", "DMBA-BA", "DMBA-HR"):
            for sem, size in ((jun, sz["mba"][prog][0]), (sen, sz["mba"][prog][1])):
                self.mba_lectures(prog, sem, sz["mba_courses"], size)
        # with a skill course for every track, Tracks 2 and 3 have 2 credits less off the timetable
        rules = (
            "credits=22; T1=3; T2=2+4; T3=1+8@S3"
            if self.sbc_choice
            else "credits=22; T1=3; T2=2+6; T3=1+10@S3"
        )
        keys10 = ["F3", "F4", "F5", "H3", "H4", "A3", "A4", "I3", "M3", "M4"][: self.x_electives]
        w10 = [4, 4, 3, 3, 3, 3, 2, 2, 2, 2][: self.x_electives]
        keys6 = ["F", "G", "H", "A", "I", "M"][: self.y_electives]
        ds.add(
            "classes",
            ["DMCOM2", jun, "", y_sec, "", "", "", "", "", "", "", "credits=22; all=2"],
        )
        ds.add(
            "classes",
            ["DMCOM2", sen, "", x_sec, "", "", "", "", "", "", "", rules],
        )
        ds.add(
            "classes",
            [
                "DMCOM1",
                one,
                "",
                o_sec,
                "",
                "",
                "",
                "",
                x_name,
                "; ".join(name for name, _b, _c in annexe),
                "No",
                rules,
            ],
        )
        # courses: Year 1 (3 core, 6 electives, one skill given to all) and the X year
        core1 = [
            self.mcourse(
                f"DC 1.{i}",
                f"Demo Core 1.{i}",
                "Core",
                "DMCOM2",
                jun,
                "3-0-1" if i == 3 else "3-1-0",
                4,
            )
            for i in (1, 2, 3)
        ]
        el1 = {
            k: self.mcourse(
                f"DE 1{k}", f"Demo Elective 1{k}", "Elective", "DMCOM2", jun, "3-1-0", 4
            )
            for k in keys6
        }
        # the skill course: one course given to everyone, or (sbc_choice) a choice of subjects
        sbc: dict[int, dict[str, str]] = {jun: {}, sen: {}}
        skill1 = skill3 = ""
        if self.sbc_choice:
            for sem in (jun, sen):
                for i in (1, 2, 3):
                    code = self.mcourse(
                        f"DS {sem}.{i}", f"Demo Skill {sem}.{i}", "Skill", "DMCOM2", sem, "1-0-1", 2
                    )
                    sbc[sem][f"SB{i}"] = code
        else:
            skill1 = self.mcourse("DS 1", "Demo Skill 1", "Skill", "DMCOM2", jun, "1-0-1", 2)
            skill3 = self.mcourse("DS 3", "Demo Skill 3", "Skill", "DMCOM2", sen, "1-0-1", 2)
        core3 = [
            self.mcourse(f"DC 3.{i}", f"Demo Core 3.{i}", "Core", "DMCOM2", sen, "3-1-0", 4)
            for i in (1, 2)
        ]
        research = self.mcourse(
            "DR 3.1", "Demo Research Core", "Research", "DMCOM2", sen, "3-1-0", 4
        )
        rm1 = self.mcourse("DR 3.2", "Demo Research Methods", "Research", "DMCOM2", sen, "2-0-0", 2)
        rm2 = self.mcourse("DR 3.3", "Demo Research Tools", "Research", "DMCOM2", sen, "0-0-2", 2)
        el3 = {
            k: self.mcourse(
                f"DE 3{k}",
                f"Demo Elective 3{k}",
                "Elective",
                "DMCOM2",
                sen,
                "3-0-1" if i in (3, 7) else "3-1-0",
                4,
            )
            for i, k in enumerate(keys10)
        }
        for cls, keys, courses in (
            ("DMCOM2", keys6, el1),
            ("DMCOM2", keys10, el3),
            ("DMCOM1", keys10, el3),
        ):
            sem = jun if courses is el1 else (one if cls == "DMCOM1" else sen)
            for k in keys:
                ds.add("elective_options", [cls, sem, k, courses[k], ""])
            for k, course in sbc[jun if courses is el1 else sen].items():
                ds.add("elective_options", [cls, sem, k, course, ""])
        # final student numbers, with tracks
        for sec, n in zip("ABC", sz["y1"], strict=True):
            for code, el, cnt in self.picks(
                sec, n, keys6, [3, 3, 2, 2, 2, 2][: len(keys6)], 2, 2, 0.0
            ):
                for code1, el1_, cnt1 in self.with_sbc(code, el, cnt, sbc[jun]):
                    ds.add("combinations", ["DMCOM2", jun, sec, code1, "; ".join(el1_), cnt1, ""])
        for cls, sem, sizes in (("DMCOM2", sen, sz["x2"]), ("DMCOM1", one, sz["x1"])):
            for sec, n in zip(("A", "B", "C", "S3"), sizes, strict=True):
                if sec == "S3":
                    for code, el, cnt in self.picks(sec, n, keys10, w10, 1, 1, 0.0):
                        for code3, el3_, cnt3 in self.with_sbc(code, el, cnt, sbc[sen]):
                            ds.add(
                                "combinations",
                                [cls, sem, sec, code3, "; ".join(el3_), cnt3, "Track 3"],
                            )
                    continue
                for code, el, cnt in self.picks(sec, n, keys10, w10, 3, 2, 0.25):
                    track = "Track 1" if len(el) == 3 else "Track 2"
                    for codex, elx, cntx in self.with_sbc(code, el, cnt, sbc[sen]):
                        ds.add(
                            "combinations",
                            [cls, sem, sec, codex, "; ".join(elx), cntx, track],
                        )
        # the course plan
        x = f"{x_name}; {o_name}"
        plan = ds.add
        for c in core1:
            plan(
                "course_plan",
                [y_name, c, "Sections A+B+C", "A; B; C", "", "", "", "", "", ""],
            )
        for k in keys6:
            plan("course_plan", [y_name, el1[k], f"Elective {k}", "", "", "", "", "", "", ""])
        if skill1:
            plan("course_plan", [y_name, skill1, "All", "A; B; C", "", "", "", "", "", ""])
        for k, course in sbc[jun].items():
            plan("course_plan", [y_name, course, f"Elective {k}", "", "", "", "", "", "", ""])
        for c in core3:
            plan("course_plan", [x, c, "Sections A+B+C", "A; B; C", "", "", "", "", "", ""])
        for c in (research, rm1, rm2):
            plan("course_plan", [x, c, "Section S3", "", "", "", "", "", "", ""])
        if skill3:
            plan("course_plan", [x, skill3, "Track 1", "A; B; C", "", "", "", "", "", ""])
        for k, course in sbc[sen].items():
            plan("course_plan", [x, course, f"Elective {k}", "", "", "", "", "", "", ""])
        for k in keys10:
            plan("course_plan", [x, el3[k], f"Elective {k}", "", "", "", "", "", "", ""])

        # teacher allocation: lecture teachers by group, tutorial lists per class
        def who(n: int) -> str:
            return "; ".join(f"Dr {self.teachers.pick(1)}" for _ in range(n))

        for c in [*core1, *core3, *[s for s in (skill1, skill3) if s]]:
            for g in ("Section A", "Section B", "Section C"):
                ds.add("teacher_allocation", [c, who(1), "Lecture", "", g])
        for c in [
            research,
            rm1,
            rm2,
            *el1.values(),
            *el3.values(),
            *sbc[jun].values(),
            *sbc[sen].values(),
        ]:
            ds.add("teacher_allocation", [c, who(1), "Lecture", "", ""])
        for c in [*core1, *el1.values()]:
            ds.add("teacher_allocation", [c, who(3), "Tutorial", "", ""])
        for c in [*core3, research, *el3.values()]:
            ds.add("teacher_allocation", [c, who(3), "Tutorial", x_name, ""])
            ds.add("teacher_allocation", [c, who(2), "Tutorial", o_name, ""])
        return ds

    def mcourse(
        self, code: str, name: str, ctype: str, prog: str, sem: int, ltp: str, credits: int
    ) -> str:
        self.ds.add(
            "courses", [code, name, "", ctype, prog, sem, credits, "", "", "", "", "", "", ltp]
        )
        return code

    def with_sbc(
        self, code: str, el: list[str], count: int, options: dict[str, str]
    ) -> list[tuple[str, list[str], int]]:
        """Share the students of one code between the skill subjects on offer (none: unchanged)."""
        if not options:
            return [(code, el, count)]
        keys = list(options)
        shares = Counter(self.rng.choices(keys, k=count))
        return [(code + k, [*el, k], shares[k]) for k in keys if shares[k]]

    def picks(
        self,
        sec: str,
        n: int,
        keys: list[str],
        weights: list[int],
        most: int,
        fewest: int,
        two_share: float,
    ) -> list[tuple[str, list[str], int]]:
        """Students of one section and the electives each chose: [(code, keys, students)]."""
        out: Counter[tuple[str, ...]] = Counter()
        for _ in range(n):
            k = fewest if self.rng.random() < two_share else most
            pool, w, chosen = list(keys), list(weights), []
            for _ in range(k):
                pick = self.rng.choices(range(len(pool)), weights=w)[0]
                chosen.append(pool.pop(pick))
                w.pop(pick)
            out[tuple(sorted(chosen, key=keys.index))] += 1
        return [(make_code(sec, list(el), []), list(el), cnt) for el, cnt in sorted(out.items())]

    def mba_lectures(self, prog: str, sem: int, n_courses: int, strength: int) -> None:
        """An MBA-like class that only has lectures (shares halls and teachers with M.Com)."""
        self.ds.add("classes", [prog, sem, strength, "", "", "", "", ""])
        for i in range(1, n_courses + 1):
            self.course_no += 1
            code = self.course(
                f"DC {prog[-2:]}{sem}.{i}",
                f"Demo Course {sem}.{self.course_no}",
                "Core",
                prog,
                sem,
                3,
            )
            self.offering(
                prog, sem, code, "All", "Lecture", "", f"Dr {self.teachers.pick(3)}", 3, "2+1"
            )

    def build(self) -> Dataset:
        if self.scale == "mcom":
            return self.build_mcom()
        ds = self.ds
        progs = [
            ("Demo MBA (International Business)", "DMBA-IB"),
            ("Demo MBA (Business Analytics)", "DMBA-BA"),
            ("Demo MBA (Human Resources)", "DMBA-HR"),
            ("Demo M.Com (2-year)", "DMCOM2"),
            ("Demo M.Com (1-year)", "DMCOM1"),
            ("Demo Ph.D. Coursework", "DPHD"),
        ]
        for name, code in progs:
            ds.add(
                "programmes",
                [
                    name,
                    code,
                    "Ph.D." if code == "DPHD" else "PG",
                    2 if code in ("DMCOM1", "DPHD") else 4,
                    "",
                ],
            )
        if self.scale == "tiny":
            self.halls(
                [
                    ("Hall 1", "Main building", 70),
                    ("Hall 2", "Main building", 40),
                    ("Hall 3", "Main building", 40),
                ]
            )
            self.teachers.create(6)
            self.mba("DMBA-BA", 3, 4, 60, (1, 10))
        elif self.scale == "small":
            self.halls(
                [
                    (f"Hall {i}", "Main building", c)
                    for i, c in enumerate([90, 70, 70, 40, 40, 36], start=1)
                ]
            )
            self.teachers.create(24)
            self.mba("DMBA-BA", 3, 6, 60, (1, 6))
            self.mba("DMBA-HR", 3, 6, 50, (1, 6))
            self.mba("DMBA-IB", 1, 6, 55, (1, 6))
            self.mcom(
                "DMCOM2", 1, [("A", 50), ("B", 48)], 3, ["F1", "F2", "H1", "M1"], 2, window=(3, 10)
            )
        else:
            tight = self.scale == "tight"
            caps = [150, 130, 120, 100, 90, 80, 80, 70, 70, 64, 60, 60]
            main = [(f"Hall {i}", "Main building", c) for i, c in enumerate(caps, start=1)]
            annexe = [("Annexe 1", "Annexe", 64), ("Annexe 2", "Annexe", 48)]
            self.halls(main + ([] if tight else annexe))
            self.teachers.create(110)
            for code in ("DMBA-IB", "DMBA-BA", "DMBA-HR"):
                for sem in (1, 3):
                    self.mba(
                        code,
                        sem,
                        8 if tight else self.rng.choice([7, 8]),
                        self.rng.randint(45, 65),
                        (1, 6),
                    )
            self.mcom(
                "DMCOM2",
                1,
                [("A", 60), ("B", 60), ("C", 58)],
                4,
                ["F1", "F2", "H1", "H2", "M1", "I1"],
                2,
                window=(3, 10),
            )
            self.mcom(
                "DMCOM2",
                3,
                [("A", 60), ("B", 62), ("C", 58)],
                3,
                ["A3", "A4", "F3", "F5", "H3", "H4", "I3", "I5", "M3", "M5"],
                3,
                tutorials=52 if tight else 40,
                track=20,
                split_popular=2,
                window=(3, 10),
            )
            self.mcom(
                "DMCOM1",
                1,
                [("A", 50), ("B", 50), ("C", 45)],
                5 if tight else 4,
                ["F1", "H1", "M1", "I1", "A1"],
                2,
                tutorials=15,
                window=(3, 10),
            )
            self.phd()
        self.teachers.availability()
        return ds


def generate(
    scale: str = "dept",
    seed: int = 42,
    sbc_choice: bool = False,
    even: bool = False,
    campus: bool = False,
    x_electives: int = 10,
    y_electives: int = 6,
    no_mba: bool = False,
) -> Dataset:
    """Synthetic department data. `sbc_choice` (mcom only): the skill course is a choice of
    subjects in every semester, as an elective is, instead of one course given to everyone."""
    if scale not in ("tiny", "small", "dept", "tight", "mcom"):
        raise ValueError("Scale must be tiny, small, dept, tight or mcom.")
    return Builder(scale, seed, sbc_choice, even, campus, x_electives, y_electives, no_mba).build()


def workbook_bytes(scale: str = "dept", seed: int = 42) -> bytes:
    from saarini.io.workbook import build_workbook

    return build_workbook(generate(scale, seed).ordered())
