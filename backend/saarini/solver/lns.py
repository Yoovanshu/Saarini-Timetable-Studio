"""Guided large-neighbourhood search on top of the fixed-aware CP-SAT model.

`improve` takes a complete timetable and, until the deadline, fixes most of it, frees a small well
chosen part (a day, two days, a student group's week, a teacher's week, or a random walk around a
painful session), re-solves that part exactly with `build.solve_once`, and keeps the result only
if the true cost (`objective.evaluate`) falls and nothing got worse in the validator. Locked and
pinned sessions are never freed, a `movable` restriction in the request is respected, and a Must
sync group is always freed as a whole. All random choices come from `random.Random(req.seed)`.

PURE: domain, ortools and the standard library only (it runs in the solver's child process).
Depends on: solver.build (requests and `solve_once`), solver.objective.
"""

from __future__ import annotations

import random
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from saarini.domain.model import TimetableModel
from saarini.domain.validator import Placed, validate
from saarini.solver import objective as ob
from saarini.solver.build import Progress, SolveRequest, solve_once, static_info

OPERATORS = ("day", "two_days", "group", "teacher", "walk")
MIN_SIZE, MAX_SIZE, START_SIZE = 15, 150, 40  # sessions freed by group / teacher / walk
SUB_LIMIT = {"day": 8.0, "two_days": 12.0, "small": 4.0}  # seconds for one sub-solve
END_MARGIN = 1.2  # stop starting sub-solves this long before the deadline
MAX_TRAJECTORY = 50
TabuKey = frozenset[int] | tuple[str, tuple[int, ...]]


class _Graph:
    """Which sessions share a student timetable or a teacher (cached per session)."""

    def __init__(self, model: TimetableModel) -> None:
        self.model = model
        self.st = static_info(model)
        self._n: dict[int, list[int]] = {}
        self.must_of: dict[int, list[tuple[int, ...]]] = defaultdict(list)
        for g in model.sync_groups:
            if g.must:
                for ids in g.tuples:
                    for i in ids:
                        self.must_of[i].append(ids)

    def neighbours(self, sid: int) -> list[int]:
        got = self._n.get(sid)
        if got is None:
            s = self.model.sessions[sid]
            seen: set[int] = set()
            for u in self.model.session_units(s):
                seen |= self.st.unit_sets[u]
            for t in s.teacher_ids:
                seen.update(self.st.by_teacher[t])
            seen.discard(sid)
            got = sorted(seen)
            self._n[sid] = got
        return got

    def close_sync(self, ids: set[int]) -> set[int]:
        """Add every member of every Must sync group that touches `ids`."""
        todo = list(ids)
        while todo:
            i = todo.pop()
            for tup in self.must_of.get(i, ()):
                for j in tup:
                    if j in self.model.sessions and j not in ids:
                        ids.add(j)
                        todo.append(j)
        return ids


def _new_stats(cost: int) -> dict[str, Any]:
    return {
        "iterations": 0,
        "accepted": 0,
        "start_cost": cost,
        "end_cost": cost,
        "seconds": 0.0,
        "ops": {
            op: {
                "tries": 0,
                "accepted": 0,
                "gain": 0,
                "seconds": 0.0,
                "optimal_nogain": 0,
                "timeout_nogain": 0,
            }
            for op in OPERATORS
        },
        "rejected": {"unplaced": 0, "clash": 0, "mismatch": 0},
        "trajectory": [[0.0, cost]],
        "sizes": {},
    }


def _thin(points: list[list[float]], keep: int) -> list[list[float]]:
    """At most `keep` points, always the first and the last."""
    if len(points) <= keep:
        return points
    step = (len(points) - 1) / (keep - 1)
    return [points[round(i * step)] for i in range(keep)]


class _Search:
    """The state of one guided search: the incumbent, its analysis and the adaptive settings."""

    def __init__(
        self,
        model: TimetableModel,
        req: SolveRequest,
        placements: dict[int, Placed],
        deadline: float,
        on_progress: Callable[[Progress], None] | None,
        should_stop: Callable[[], bool] | None,
        offset: float,
        bound: float,
    ) -> None:
        self.model = model
        self.req = req
        self.deadline = deadline
        self.on_progress = on_progress
        self.should_stop = should_stop
        self.offset = offset
        self.bound = bound
        self.rng = random.Random(req.seed)
        self.graph = _Graph(model)
        self.started = time.perf_counter()
        self.cur = dict(placements)
        self.det = ob.analyse(model, self.cur, detail=True)
        self.cost = self.det.total
        self.base_clashes = validate(model, list(self.cur.values())).clashes
        self.n_unplaced = sum(1 for s in model.sessions if s not in self.cur)
        self.stats = _new_stats(self.cost)
        self.size: dict[str, float] = dict.fromkeys(("group", "teacher", "walk"), float(START_SIZE))
        self.recent: dict[str, list[float]] = {op: [0.0, 0.0] for op in OPERATORS}  # gain, secs
        self.tabu: set[TabuKey] = set()
        self.days = list(model.days)
        self.pool: list[int] = []
        self.skips = 0  # tabu neighbourhoods drawn in a row
        self._refresh_pool()

    # ---- what may be freed
    def can_free(self, sid: int) -> bool:
        p = self.cur.get(sid)
        if p is None or p.locked or self.model.sessions[sid].pin is not None:
            return False
        movable = self.req.movable
        return movable is None or sid in movable

    def _refresh_pool(self) -> None:
        self.pool = [sid for sid in self.cur if self.can_free(sid)]

    # ---- neighbourhoods
    def _pick(self, items: list[Any], weights: list[float]) -> Any:
        return self.rng.choices(items, weights=weights, k=1)[0]

    def _day_weights(self) -> list[float]:
        per: dict[int, float] = defaultdict(float)
        for c, _g, d in self.det.group_days:
            per[d] += c
        for c, _t, d in self.det.teacher_days:
            per[d] += c
        return [per.get(d, 0.0) + 1.0 for d in self.days]

    def _on_day(self, ids: Any, day: int) -> set[int]:
        return {i for i in ids if i in self.cur and self.cur[i].day == day}

    def _grow(self, core: set[int], target: int, day: int | None) -> set[int]:
        out = set(core)
        tries = 0
        while len(out) < target and tries < target * 20:
            tries += 1
            a = self.rng.choice(tuple(out))
            nb = self.graph.neighbours(a)
            if not nb:
                continue
            b = self.rng.choice(nb)
            if b in out or not self.can_free(b):
                continue
            if day is not None and self.cur[b].day != day and self.rng.random() < 0.7:
                continue
            out.add(b)
        return out

    def _with_neighbours(self, own: list[int], day: int, target: int) -> set[int]:
        """`own` plus a sample of the sessions on `day` that share a student or teacher."""
        core = set(own)
        near: set[int] = set()
        for i in self._on_day(own, day):
            near.update(self._on_day(self.graph.neighbours(i), day))
        near -= core
        room = max(0, target - len(core))
        if len(near) > room:
            near = set(self.rng.sample(sorted(near), room))
        return core | near

    def _days_set(self, days: tuple[int, ...]) -> set[int]:
        return {i for i, p in self.cur.items() if p.day in days and self.can_free(i)}

    def neighbourhood(self, op: str) -> tuple[set[int], TabuKey | None, float, str]:
        """(sessions to free, tabu key for a set of days, time limit, operator actually used)."""
        if op == "two_days" and len(self.days) < 2:
            op = "day"
        if op == "day":
            d = self._pick(self.days, self._day_weights())
            return self._days_set((d,)), ("day", (d,)), SUB_LIMIT["day"], op
        if op == "two_days":
            w = self._day_weights()
            d1 = self._pick(self.days, w)
            rest = [d for d in self.days if d != d1]
            d2 = self._pick(rest, [w[self.days.index(d)] for d in rest])
            key = ("two_days", tuple(sorted((d1, d2))))
            return self._days_set((d1, d2)), key, SUB_LIMIT["two_days"], op
        target = int(self.size[op])
        core: set[int]
        seedday: int | None
        if op == "group" and self.det.group_days:
            top = self.det.group_days[:30]
            _c, g, d = self._pick(top, [t[0] for t in top])
            own = [i for i in self.graph.st.groups[g] if i in self.cur]
            core, seedday = self._with_neighbours(own, d, target), d
        elif op == "teacher" and self.det.teacher_days:
            top = self.det.teacher_days[:30]
            _c, t, d = self._pick(top, [x[0] for x in top])
            own = [i for i in self.graph.st.by_teacher[t] if i in self.cur]
            core, seedday = self._with_neighbours(own, d, target), d
        else:  # a walk (also the fallback when there is no wait to attack)
            if not self.pool:
                return set(), None, 0.0, "walk"
            s0 = self._pick(self.pool, [self.det.pain.get(i, 0) + 1.0 for i in self.pool])
            core, seedday, op = {s0}, self.cur[s0].day, "walk"
            target = int(self.size["walk"])
        ids = self._grow({i for i in core if self.can_free(i)}, target, seedday)
        ids = {i for i in self.graph.close_sync(ids) if self.can_free(i)}
        return ids, None, SUB_LIMIT["small"], op

    def _op_weights(self) -> list[float]:
        gps = [
            self.recent[o][0] / self.recent[o][1] if self.recent[o][1] > 1e-9 else 0.0
            for o in OPERATORS
        ]
        top = max(gps) if max(gps) > 0 else 1.0
        return [1.0 + 5.0 * g / top for g in gps]

    # ---- one iteration
    def _sub_solve(self, ids: set[int], limit: float) -> Any:
        sreq = SolveRequest(
            mode="improve",
            current=self.cur,
            movable=ids,
            time_limit=limit,
            seed=self.rng.randint(1, 10**6),
            workers=self.req.workers,
            allow_unplaced=self.req.allow_unplaced,
            hint=self.cur,
            keep_placed=set(self.cur),
            objective="full",
        )
        return solve_once(self.model, sreq, None, self.should_stop, "polish", 0.0)

    def _outside_moved(self, cand: dict[int, Placed], ids: set[int]) -> bool:
        """Did anything outside the freed set change, or did a session outside `movable` appear?"""
        movable = self.req.movable
        for sid, p in cand.items():
            old = self.cur.get(sid)
            if old is None:
                if movable is not None and sid not in movable:
                    return True
            elif sid not in ids and (p.day, p.start, p.hall_id) != (
                old.day,
                old.start,
                old.hall_id,
            ):
                return True
        return any(sid not in cand and sid not in ids for sid in self.cur)

    def _consider(self, cand: dict[int, Placed], ids: set[int]) -> int:
        """Accept `cand` if it is really better and no worse for the validator; return the gain."""
        stats = self.stats
        if self._outside_moved(cand, ids):
            stats["rejected"]["mismatch"] += 1
            return 0
        new_cost, _ = ob.evaluate(self.model, cand)
        unplaced = sum(1 for s in self.model.sessions if s not in cand)
        if unplaced > self.n_unplaced:
            stats["rejected"]["unplaced"] += 1
            return 0
        if new_cost >= self.cost:
            return 0
        clashes = validate(self.model, list(cand.values())).clashes
        if clashes > self.base_clashes:
            stats["rejected"]["clash"] += 1
            return 0
        gain = self.cost - new_cost
        changed = {
            i
            for i in cand
            if i not in self.cur
            or (cand[i].day, cand[i].start, cand[i].hall_id)
            != (self.cur[i].day, self.cur[i].start, self.cur[i].hall_id)
        }
        self.cur, self.cost = cand, new_cost
        self.base_clashes, self.n_unplaced = clashes, unplaced
        self.det = ob.analyse(self.model, self.cur, detail=True)
        self._refresh_pool()
        self._release_tabu(changed)
        stats["accepted"] += 1
        stats["trajectory"].append([round(time.perf_counter() - self.started, 1), new_cost])
        self.progress()
        return gain

    def _release_tabu(self, changed: set[int]) -> None:
        """Forget the neighbourhoods the accepted change touched."""

        def touched(key: TabuKey) -> bool:
            if isinstance(key, frozenset):
                return bool(key & changed)
            return any(self.cur[i].day in key[1] for i in changed if i in self.cur)

        self.tabu = {k for k in self.tabu if not touched(k)}

    def _learn(
        self, op: str, res: Any, accepted: bool, gain: int, seconds: float, tabu_key: TabuKey
    ) -> None:
        st_op = self.stats["ops"][op]
        if not accepted:
            if res.status == "optimal":
                st_op["optimal_nogain"] += 1
                self.tabu.add(tabu_key)
                if op in self.size:
                    self.size[op] = min(MAX_SIZE, self.size[op] * 1.25)
            elif op in self.size:
                st_op["timeout_nogain"] += 1
                self.size[op] = max(MIN_SIZE, self.size[op] * 0.75)
        r = self.recent[op]
        r[0] = r[0] * 0.9 + gain
        r[1] = r[1] * 0.9 + seconds

    def step(self, op: str) -> bool:
        """One neighbourhood. Returns False when the search has nothing left to try."""
        ids, day_key, limit, op = self.neighbourhood(op)
        if not ids:
            return True
        tabu_key: TabuKey = day_key if day_key is not None else frozenset(ids)
        st_op = self.stats["ops"][op]
        if tabu_key in self.tabu:
            self.skips += 1
            return self.skips <= 400
        self.skips = 0
        t0 = time.perf_counter()
        res = self._sub_solve(ids, min(limit, self.deadline - t0))
        dt = time.perf_counter() - t0
        self.stats["iterations"] += 1
        st_op["tries"] += 1
        st_op["seconds"] += dt
        gain = 0
        if res.status in ("optimal", "feasible", "stopped") and res.placements:
            gain = self._consider({p.session_id: p for p in res.placements}, ids)
        if gain:
            st_op["accepted"] += 1
            st_op["gain"] += gain
        self._learn(op, res, gain > 0, gain, dt, tabu_key)
        return True

    def progress(self) -> None:
        if self.on_progress:
            placed = len(self.cur)
            self.on_progress(
                Progress(
                    "polish",
                    self.offset + time.perf_counter() - self.started,
                    self.cost,
                    self.bound,
                    placed,
                    len(self.model.sessions) - placed,
                    self.stats["accepted"],
                )
            )

    def run(self) -> None:
        self.progress()
        while self.pool:
            if time.perf_counter() >= self.deadline - END_MARGIN:
                break
            if self.should_stop and self.should_stop():
                break
            op = self._pick(list(OPERATORS), self._op_weights())
            if not self.step(op):
                self.stats["exhausted"] = True
                break

    def finish(self) -> dict[str, Any]:
        stats = self.stats
        stats["end_cost"] = self.cost
        stats["seconds"] = round(time.perf_counter() - self.started, 1)
        stats["sizes"] = {k: round(v) for k, v in self.size.items()}
        stats["trajectory"] = _thin(stats["trajectory"], MAX_TRAJECTORY)
        for op in OPERATORS:
            stats["ops"][op]["seconds"] = round(stats["ops"][op]["seconds"], 1)
        return stats


def improve(
    model: TimetableModel,
    req: SolveRequest,
    placements: dict[int, Placed],
    deadline: float,
    on_progress: Callable[[Progress], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    offset: float = 0.0,
    bound: float = 0.0,
) -> tuple[dict[int, Placed], dict[str, Any]]:
    """Improve a complete timetable until `deadline` (a `time.perf_counter()` value) or until
    `should_stop()`. Returns the best timetable (never costlier than the one given, never with
    more unplaced sessions or validator clashes) and a small JSON-friendly `stats` dict.
    `offset` is the seconds already spent (for progress events); `bound` is reported as is."""
    search = _Search(model, req, placements, deadline, on_progress, should_stop, offset, bound)
    search.run()
    return search.cur, search.finish()
