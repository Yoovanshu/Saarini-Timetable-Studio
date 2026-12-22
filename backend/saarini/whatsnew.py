"""What's new (spec 16): shown once after an update. Newest first. Plain sentences for admins.

Depends on: nothing. Add an entry for each release; the first entry whose version matches the
running version is shown once (then `settings.whats_new_seen` remembers it).
"""

from __future__ import annotations

NOTES: list[tuple[str, list[str]]] = [
    (
        "1.4.0",
        [
            "Practicals are now made in two groups, Group A and Group B, for MBA classes: choose "
            "the structure 'Lecture + practical in Group A and Group B (automatic)'. A course with "
            "3 lecture periods and 1 practical takes 5 periods a week.",
            "New Rules setting 'Longest wait between two classes' (2 free periods to start with): "
            "a student's classes are kept together, and a longer wait is shown as a warning.",
            "Teachers' wishes still come first, most of all for senior and Important teachers.",
            "New Rules setting 'Longest wait between a teacher's classes', off to start with: "
            "choose 1 to 4 free periods and a teacher's classes of a day are kept together.",
            "M.Com: after Generate, the button 'Fit tutorial groups to this timetable' (in Clashes & "
            "warnings) swaps students between tutorial groups so they wait much less. Nothing else "
            "moves. MBA is not affected.",
        ],
    ),
    (
        "1.3.0",
        [
            "M.Com tutorials: when the 1-year and 2-year X year share a group, the 2-year "
            "students come first, and the 1-year students fill the spare places and then get "
            "groups of their own.",
            "The 1-year class's tutorial halls (the annexe) are now for tutorials only, and "
            "2-year tutorials prefer the main building. MBA and all lectures stay in the main "
            "building.",
            "Readiness warns when a lecture is bigger than the biggest hall; use Split into groups.",
            "MBA works exactly as before.",
        ],
    ),
    (
        "1.2.0",
        [
            "Teachers now have five levels (Senior Professor down to tutors and guests), and an "
            "Important switch: an Important teacher's preferred times become hard rules.",
            "M.Com: the 1-year and 2-year X year can share tutorial groups, and a tick on the "
            "programme (Core courses first) keeps core courses before electives, skill courses "
            "and tutorials. Tutorials get a 1 to 5 scale on the Rules page.",
            "Skill courses work as a choice of subjects in every semester.",
            "Halls can be kept free for student activities after a time you choose (optional).",
            "MBA works exactly as before.",
        ],
    ),
    (
        "1.1.0",
        [
            "M.Com support: shared lectures for the 2-year and 1-year X year, tracks, and "
            "tutorials and practicals grouped for you (30 students at most, small ones in "
            "faculty cabins).",
            "One setup workbook for the whole term: download it, fill it in, upload it. Paste "
            "Google Form results straight into Student choices.",
            "Only have subject totals? Get the lectures now and place tutorials later.",
            "MBA works exactly as before.",
        ],
    ),
    (
        "1.0.2",
        [
            "Teachers can wait: timetables can be generated before anyone is chosen to teach. "
            "Leave the teacher blank (TBA) and add names later.",
            "Courses: tick several and delete them in one go (1.0.1).",
        ],
    ),
    (
        "1.0.1",
        [
            "Courses: tick several courses and delete them in one go. Courses that a term "
            "already uses are kept, and you are told which.",
        ],
    ),
    (
        "1.0.0",
        [
            "Make weekly timetables for halls, classes and teachers, clash-free and automatic.",
            "Drag and drop to fine-tune, with clashes and warnings shown as you go.",
            "Export to Excel and PDF, in your office's hall-wise layout or by class and teacher.",
            "Start each new term as a copy of an earlier one, and publish when you're ready.",
        ],
    ),
]


def notes_for(version: str) -> list[str]:
    for v, items in NOTES:
        if version.startswith(v):
            return items
    return []
