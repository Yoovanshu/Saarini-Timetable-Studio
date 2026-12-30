# How a timetable is made

## From courses to sessions

Each course a class takes is split into lectures, tutorials and practicals, each with its periods
per week and teachers. Three periods become, for example, a double and a single. Each of these
blocks is a *session* that needs a day, a start period and usually a hall.

## Students as units

A class is cut into the smallest sets of students who always sit together (one group from each way
the class is divided). Every audience is then a set of these units, held as a bit mask. Two sessions
clash for students exactly when their masks overlap, which handles elective combinations and
parallel groups without special cases.

## Rules that are never broken

- A teacher or a group of students is in one place at a time.
- A hall holds one session per period, has the equipment asked for, and has enough seats (a term
  can allow a small overflow, which is then counted against the result).
- A double period stays on one day, in one hall, and never crosses a lunch break.
- Unavailable times and locked or fixed sessions are respected.

## Wishes, weighed against each other

Teacher preferred and avoided times, few idle gaps for students and teachers, spreading a subject
across the week, staying in one building, a hall that fits, and your own rules written on the Rules
screen. Each has an importance level; when not everything fits, the lower ones give way first.

## Solving

`solver/build.py` builds a CP-SAT model for OR-Tools. It starts from a quick greedy timetable and
`solver/lns.py` then improves it: keep most of it fixed, free a small part (a day, one teacher's
week, one class's week), solve that part again, and keep the change only if the result is better.
You can choose a quick, standard or thorough search and stop early keeping the best found.

If something cannot be placed, it is reported with the reason instead of being silently dropped.
`scripts/audit/` holds separate checkers that verify a finished timetable and its printed files.
