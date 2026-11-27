"""
Joint course timetabling and student sectioning as a CP-SAT model, with an
explicit assumption layer over the relaxable constraint families.

Constraint numbering follows the paper (Section III) and, where it coincides,
the C1-C8 numbering of Rappos et al. (2022).

DELIBERATE DIVERGENCE FROM ITC-2019
-----------------------------------
In the ITC-2019 formulation a student clash is permitted and penalised. Here
the clash constraint is HARD. That is the modelling choice which makes an
over-subscribed instance genuinely infeasible, and therefore the choice which
gives the diagnosis procedure something to diagnose. It must be stated as an
assumption in the paper; it is not an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence, Set, Tuple

from ortools.sat.python import cp_model

from .instance import Instance, Klass, TimeAssignment


# --------------------------------------------------------------------------
# Relaxable constraint bookkeeping
# --------------------------------------------------------------------------

FAMILY_LIMIT = "class_limit"
FAMILY_ROOMCAP = "room_capacity"
FAMILY_AVAIL = "availability"
FAMILY_DEMAND = "course_demand"

ALL_FAMILIES = (FAMILY_LIMIT, FAMILY_ROOMCAP, FAMILY_AVAIL, FAMILY_DEMAND)


@dataclass(frozen=True)
class Relaxable:
    """One relaxable constraint, carrying its provenance.

    `description` is what makes a domain-level explanation possible: a conflict
    is reported in these terms, never as constraint indices.
    """
    key: str
    family: str
    description: str
    # the modelling elements this constraint is about, for attribution
    class_id: Optional[str] = None
    student_id: Optional[str] = None
    course_id: Optional[str] = None
    room_id: Optional[str] = None

    def __str__(self) -> str:
        return self.description


class JointModel:
    """Builds the CP-SAT model and exposes the assumption literals."""

    def __init__(
        self,
        inst: Instance,
        hard_clash: bool = True,
        demand_granularity: str = "student",
        restrict_to: Optional[Sequence[str]] = None,
        overlap_encoding: Literal["pairwise", "arithmetic", "hybrid"] = "pairwise",
    ):
        """
        demand_granularity
            'student' - one relaxable per (student, course). Precise enough to
                        support per-student repair incidence, but the number of
                        assumptions grows with |S| x |O| and conflicts become
                        large and unreadable.
            'course'  - one relaxable per course, shared by every student who
                        requested it. Conflicts stay small and legible, at the
                        cost of a blunter repair.

        restrict_to
            Optional list of course ids. When given, demand relaxables are
            created at 'student' granularity for these courses only and at
            'course' granularity elsewhere. This is the refinement step of the
            two-level diagnosis scheme.

        overlap_encoding
            How q[c1,c2] is linked to the chosen time options. Both modes are
            exact and leave the feasible set projected onto (x, y, z, Z, q)
            identical; they differ only in how many constraints that takes.

            'pairwise'   - the reference implementation and the DEFAULT. One
                           clause per overlapping option combination, so
                           O(|T_c1| x |T_c2|) per pair. See _link_overlap.
            'arithmetic' - the Phase 3F decomposition: the overlap predicate is
                           split into day-sharing, week-sharing and interval
                           separation over auxiliary variables that are
                           functionally determined by x, costing O(shared days
                           + shared weeks) per pair and nothing in |T_c|. See
                           _arith_prepare and _arith_link_pair.
            'hybrid'     - choose per pair between the two encodings above
                           with a lightweight deterministic cost rule. Since
                           both choices are exact, the rule affects model SIZE
                           only, never the feasible set. See _hybrid_link_pair.

            The arithmetic auxiliaries are hard and assumption-free: none is
            registered in self.relaxables, none is an assumption literal and
            none receives an objective coefficient.
        """
        if demand_granularity not in ("student", "course"):
            raise ValueError("demand_granularity must be 'student' or 'course'")
        if overlap_encoding not in ("pairwise", "arithmetic", "hybrid"):
            raise ValueError(
                "overlap_encoding must be 'pairwise', 'arithmetic' or 'hybrid', "
                f"got {overlap_encoding!r}"
            )
        self.overlap_encoding = overlap_encoding
        self.inst = inst
        self.hard_clash = hard_clash
        self.demand_granularity = demand_granularity
        self.restrict_to = set(restrict_to) if restrict_to is not None else None
        self.m = cp_model.CpModel()

        self.x: Dict[Tuple[str, int], cp_model.IntVar] = {}
        self.y: Dict[Tuple[str, str], cp_model.IntVar] = {}
        self.z: Dict[Tuple[str, str], cp_model.IntVar] = {}
        self.Z: Dict[Tuple[str, str], cp_model.IntVar] = {}
        self.q: Dict[Tuple[str, str], cp_model.IntVar] = {}

        self.relaxables: Dict[str, Relaxable] = {}
        self.assumption: Dict[str, cp_model.IntVar] = {}

        self._elig: Dict[str, Set[str]] = {
            s: inst.eligible_classes(s) for s in inst.students
        }

        # Private memoisation state for _link_overlap. Built lazily on its
        # first call. None of it enters the model; see _link_overlap.
        self._pattern_id: Dict[TimeAssignment, int] = {}
        self._patterns_by_id: List[Optional[TimeAssignment]] = []
        self._class_signature: Dict[str, Tuple[int, ...]] = {}
        self._pattern_overlap: Dict[int, bool] = {}
        self._overlap_indices_cache: Dict[
            Tuple[Tuple[int, ...], Tuple[int, ...]], List[Tuple[int, int]]
        ] = {}

        # Private index for the student-clash loop, built lazily. See
        # _student_index.
        self._class_students: Optional[Dict[str, List[str]]] = None
        self._class_student_set: Optional[Dict[str, frozenset]] = None

        # Class pairs whose overlap clauses have already been emitted. See
        # _link_overlap for why recording the PAIR is equivalent to recording
        # each clause identity.
        self._overlap_pairs_emitted: Set[Tuple[str, str]] = set()

        self._init_overlap_state()

        self._build()

    def _init_overlap_state(self) -> None:
        """Every field the overlap encodings keep, in one place.

        Declared here rather than inline in __init__ so that the only
        definition of this state lives next to the code that uses it, and so
        that an isolation harness can bring a bare JointModel up to the same
        state without restating the list.

        None of it is relaxable, none of it is an assumption literal and none
        of it enters the objective.
        """
        # arithmetic encoding (F1-F4 per class, F5-F9 per pair)
        self._arith_ready = False
        self._arith_s: Dict[str, cp_model.IntVar] = {}
        self._arith_e: Dict[str, cp_model.IntVar] = {}
        self._arith_span: Dict[str, Tuple[int, int]] = {}
        self._arith_day: Dict[str, Dict[int, cp_model.IntVar]] = {}
        self._arith_week: Dict[str, Dict[int, cp_model.IntVar]] = {}
        self._arith_class_aux = 0
        self._arith_pair_aux = 0
        self._arith_class_cons = 0
        self._arith_pair_cons = 0

        # hybrid selector inputs
        self._hyb_ready = False
        self._hyb_n_options: Dict[str, int] = {}
        self._hyb_day_count: Dict[str, Dict[int, int]] = {}
        self._hyb_week_count: Dict[str, Dict[int, int]] = {}

        # per-pair accounting. These three partition the distinct pairs
        # exactly, in every mode; see _hybrid_link_pair.
        self._arith_pairs = 0
        self._pairwise_pairs = 0
        self._skipped_pairs = 0
        # emitted sizes, and what the selector predicted they would be
        self._pairwise_clauses = 0
        self._est_pairwise = 0
        self._est_arith = 0

    # ------------------------------------------------------------------
    # assumption plumbing
    # ------------------------------------------------------------------

    def _relaxable(self, r: Relaxable) -> cp_model.IntVar:
        """Register a relaxable constraint, reusing the literal if this key has
        already been seen (which is how a shared, course-level assumption comes
        to govern many students' constraints)."""
        existing = self.assumption.get(r.key)
        if existing is not None:
            return existing
        lit = self.m.NewBoolVar(f"a::{r.key}")
        self.relaxables[r.key] = r
        self.assumption[r.key] = lit
        return lit

    def _demand_relaxable(self, sid: str, course_id: str) -> cp_model.IntVar:
        """Pick the granularity for this (student, course) demand constraint."""
        fine = self.demand_granularity == "student"
        if self.restrict_to is not None:
            fine = course_id in self.restrict_to
        if fine:
            return self._relaxable(
                Relaxable(
                    key=f"{FAMILY_DEMAND}::{sid}::{course_id}",
                    family=FAMILY_DEMAND,
                    description=f"student {sid} receives the requested course {course_id}",
                    student_id=sid,
                    course_id=course_id,
                )
            )
        n = sum(
            1 for s in self.inst.students.values() if course_id in s.course_ids
        )
        return self._relaxable(
            Relaxable(
                key=f"{FAMILY_DEMAND}::{course_id}",
                family=FAMILY_DEMAND,
                description=(
                    f"all {n} students who requested course {course_id} receive it"
                ),
                course_id=course_id,
            )
        )

    def assumption_literals(self, keys: Optional[Sequence[str]] = None):
        keys = list(self.relaxables) if keys is None else list(keys)
        return [self.assumption[k] for k in keys]

    # ------------------------------------------------------------------
    # model construction
    # ------------------------------------------------------------------

    def _build(self) -> None:
        inst, m = self.inst, self.m

        # ---- variables -------------------------------------------------
        for cid, k in inst.classes.items():
            for ti in range(len(k.times)):
                self.x[cid, ti] = m.NewBoolVar(f"x[{cid},{ti}]")
            for ro in k.rooms:
                self.y[cid, ro.room_id] = m.NewBoolVar(f"y[{cid},{ro.room_id}]")

        for sid, elig in self._elig.items():
            for cid in elig:
                self.z[sid, cid] = m.NewBoolVar(f"z[{sid},{cid}]")
            for course_id in inst.students[sid].course_ids:
                course = inst.courses.get(course_id)
                if course is None:
                    continue
                for cfg in course.configs:
                    self.Z[sid, cfg.id] = m.NewBoolVar(f"Z[{sid},{cfg.id}]")

        # ---- C1: exactly one time per class ---------------------------
        for cid, k in inst.classes.items():
            if k.times:
                m.AddExactlyOne(self.x[cid, ti] for ti in range(len(k.times)))

        # ---- C2: exactly one room where applicable --------------------
        for cid, k in inst.classes.items():
            if k.needs_room:
                m.AddExactlyOne(self.y[cid, ro.room_id] for ro in k.rooms)

        # ---- overlap indicators q[c,c'] -------------------------------
        pairs = inst.conflict_pairs()
        self._pairs = pairs
        for (c1, c2) in pairs:
            self.q[c1, c2] = m.NewBoolVar(f"q[{c1},{c2}]")
        self._link_overlap(pairs)

        # room clash needs overlap indicators for room-sharing pairs too
        room_pairs = self._room_sharing_pairs()
        for (c1, c2) in room_pairs:
            if (c1, c2) not in self.q:
                self.q[c1, c2] = m.NewBoolVar(f"q[{c1},{c2}]")
        self._link_overlap(room_pairs)

        # ---- C8: no two classes in one room at one time ---------------
        for (c1, c2) in room_pairs:
            shared = {ro.room_id for ro in inst.classes[c1].rooms} & {
                ro.room_id for ro in inst.classes[c2].rooms
            }
            for rid in shared:
                m.Add(
                    self.y[c1, rid] + self.y[c2, rid] + self.q[c1, c2] <= 2
                )

        # ---- C5: one configuration per requested course ---------------
        for sid in inst.students:
            for course_id in inst.students[sid].course_ids:
                course = inst.courses.get(course_id)
                if course is None:
                    continue
                m.AddExactlyOne(self.Z[sid, cfg.id] for cfg in course.configs)

        # ---- C3 (RELAXABLE): one class per subpart of chosen config ---
        for sid in inst.students:
            for course_id in inst.students[sid].course_ids:
                course = inst.courses.get(course_id)
                if course is None:
                    continue
                lit = self._demand_relaxable(sid, course_id)
                for cfg in course.configs:
                    for sp in cfg.subparts:
                        expr = sum(
                            self.z[sid, c] for c in sp.class_ids
                            if (sid, c) in self.z
                        )
                        m.Add(expr == self.Z[sid, cfg.id]).OnlyEnforceIf(lit)
                        # when the assumption is dropped, the student may
                        # simply not be placed in this subpart
                        m.Add(expr <= self.Z[sid, cfg.id]).OnlyEnforceIf(lit.Not())

        # ---- C4: parent class implication -----------------------------
        for sid, elig in self._elig.items():
            for cid in elig:
                parent = inst.classes[cid].parent
                if parent and (sid, parent) in self.z:
                    m.Add(self.z[sid, cid] <= self.z[sid, parent])

        # ---- C6 (RELAXABLE): class enrolment limit --------------------
        for cid, k in inst.classes.items():
            enrolled = [self.z[s, cid] for s in inst.students if (s, cid) in self.z]
            if not enrolled:
                continue
            lit = self._relaxable(
                Relaxable(
                    key=f"{FAMILY_LIMIT}::{cid}",
                    family=FAMILY_LIMIT,
                    description=(
                        f"section {cid} of course {k.course_id} holds at most "
                        f"{k.limit} students"
                    ),
                    class_id=cid,
                    course_id=k.course_id,
                )
            )
            m.Add(sum(enrolled) <= k.limit).OnlyEnforceIf(lit)

        # ---- room capacity (RELAXABLE) --------------------------------
        for cid, k in inst.classes.items():
            if not k.needs_room:
                continue
            enrolled = [self.z[s, cid] for s in inst.students if (s, cid) in self.z]
            if not enrolled:
                continue
            cap_expr = sum(
                inst.rooms[ro.room_id].capacity * self.y[cid, ro.room_id]
                for ro in k.rooms
                if ro.room_id in inst.rooms
            )
            lit = self._relaxable(
                Relaxable(
                    key=f"{FAMILY_ROOMCAP}::{cid}",
                    family=FAMILY_ROOMCAP,
                    description=(
                        f"section {cid} of course {k.course_id} fits within the "
                        f"seating capacity of the room assigned to it"
                    ),
                    class_id=cid,
                    course_id=k.course_id,
                )
            )
            m.Add(sum(enrolled) <= cap_expr).OnlyEnforceIf(lit)

        # ---- C7 (RELAXABLE): room unavailability ----------------------
        for cid, k in inst.classes.items():
            for ro in k.rooms:
                room = inst.rooms.get(ro.room_id)
                if room is None or not room.unavailable:
                    continue
                bad = [
                    ti for ti, t in enumerate(k.times)
                    if not room.is_available_for(t)
                ]
                if not bad:
                    continue
                lit = self._relaxable(
                    Relaxable(
                        key=f"{FAMILY_AVAIL}::{cid}::{ro.room_id}",
                        family=FAMILY_AVAIL,
                        description=(
                            f"room {ro.room_id} is not used by section {cid} "
                            f"during the periods it is unavailable"
                        ),
                        class_id=cid,
                        room_id=ro.room_id,
                    )
                )
                for ti in bad:
                    m.Add(
                        self.x[cid, ti] + self.y[cid, ro.room_id] <= 1
                    ).OnlyEnforceIf(lit)

        # ---- student clash (HARD - see module docstring) --------------
        #
        # Student eligibility indexing. The constraint, its variables, its
        # coefficients, its bound and the order of emission are all exactly as
        # before; what changed is that the loop no longer walks every student
        # for every conflict pair to discover that most of them are eligible
        # for neither class. Measured on the official instances, that scan was
        # 98.2% waste on muni-fi-spr16 (115,456,518 candidate iterations for
        # 2,065,730 constraints) and 93.4% on yach-fal17.
        #
        # This is not a new clash formulation, an aggregation or a relaxation:
        # the per-student constraint z[s,c1] + z[s,c2] + q[c1,c2] <= 2 is
        # emitted for exactly the same (pair, student) combinations.
        if self.hard_clash:
            ordered, member = self._student_index()
            z, q_of = self.z, self.q
            empty: frozenset = frozenset()
            for (c1, c2) in pairs:
                a = ordered.get(c1)
                b = ordered.get(c2)
                if not a or not b:
                    continue
                # filter the shorter list against the other class's set; both
                # lists are subsequences of inst.students, so either choice
                # yields the same students in the same order
                if len(a) <= len(b):
                    outer, other = a, member.get(c2, empty)
                else:
                    outer, other = b, member.get(c1, empty)
                q = q_of[c1, c2]
                for sid in outer:
                    if sid in other:
                        m.Add(z[sid, c1] + z[sid, c2] + q <= 2)

        self._build_objective()

    # ------------------------------------------------------------------

    def _student_index(self) -> Tuple[Dict[str, List[str]], Dict[str, frozenset]]:
        """class id -> the students for which a z variable exists, IN ORDER.

        The predicate the student-clash loop tests is membership in `self.z`,
        not "requests the course": z[s,c] exists exactly when c is in
        eligible_classes(s). This index is therefore built from `self.z`
        itself, so it cannot drift from the condition it replaces.

        ORDER. `self._elig` is built by comprehension over `inst.students`, and
        `self.z` is populated by iterating it, so `self.z`'s key order groups
        students in `inst.students` order. Appending in that order gives each
        class a student list that is a SUBSEQUENCE of `inst.students`. Filtering
        one such list by membership in another class's set therefore yields the
        eligible students in `inst.students` order -- the order the former
        `for sid in inst.students` loop emitted them in -- whichever of the two
        lists is filtered.

        Returned as (ordered lists, membership sets): the lists carry the
        emission order, the sets make the intersection cheap. Ordering is a
        property of emission, not of the index's semantics.
        """
        if self._class_students is None:
            ordered: Dict[str, List[str]] = {}
            for (sid, cid) in self.z:
                ordered.setdefault(cid, []).append(sid)
            self._class_students = ordered
            self._class_student_set = {
                cid: frozenset(sids) for cid, sids in ordered.items()
            }
        return self._class_students, self._class_student_set

    def _intern_patterns(self) -> None:
        """Give every distinct TimeAssignment value an integer id, once.

        TimeAssignment is a frozen dataclass, so equal values are
        interchangeable and a value can serve as a dict key. Interning lets the
        two caches below key on tuples of small ints instead of tuples of
        dataclasses, which is what makes the lookups cheaper than the predicate
        they replace.

        A class signature is the tuple of ids of its time options, IN ORDER.
        Because ids are in bijection with distinct values, two classes share a
        signature if and only if their option lists are equal element for
        element, in the same order. Two genuinely different option lists can
        therefore never share a cache entry.
        """
        if self._class_signature:
            return
        for cid, k in self.inst.classes.items():
            ids = []
            for t in k.times:
                pid = self._pattern_id.get(t)
                if pid is None:
                    pid = len(self._pattern_id)
                    self._pattern_id[t] = pid
                ids.append(pid)
            self._class_signature[cid] = tuple(ids)
        n = len(self._pattern_id)
        self._n_patterns = n
        self._patterns_by_id = [None] * n
        for t, pid in self._pattern_id.items():
            self._patterns_by_id[pid] = t

    def _overlaps_by_id(self, i: int, j: int) -> bool:
        """TimeAssignment.overlaps for interned ids, memoised.

        The predicate itself is unchanged and still the only thing consulted;
        this only stops it being recomputed for a value pair already seen.
        Symmetry is deliberately NOT assumed: each ordered (i, j) is resolved
        by calling overlaps() on those two values.

        A dict keyed on a packed (i, j) integer rather than a dense matrix: the
        official agh-fis-spr17 has 10,039 distinct patterns, and preallocating
        10,039 x 10,039 cost 800 MB before a single clause was emitted. The
        dict grows only with the value pairs actually asked about.
        """
        key = i * self._n_patterns + j
        cached = self._pattern_overlap.get(key)
        if cached is None:
            cached = self._patterns_by_id[i].overlaps(self._patterns_by_id[j])
            self._pattern_overlap[key] = cached
        return cached

    def _overlap_indices(self, c1: str, c2: str) -> List[Tuple[int, int]]:
        """The (i1, i2) option-index pairs that overlap, for one class pair.

        Cached on the pair of class signatures. The list is produced with i1 in
        the outer position and i2 in the inner one, ascending, which is exactly
        the order the former nested loops visited them in -- so the clause
        emission sequence is unchanged.
        """
        s1 = self._class_signature[c1]
        s2 = self._class_signature[c2]
        key = (s1, s2)
        cached = self._overlap_indices_cache.get(key)
        if cached is None:
            cached = [
                (i1, i2)
                for i1, p1 in enumerate(s1)
                for i2, p2 in enumerate(s2)
                if self._overlaps_by_id(p1, p2)
            ]
            self._overlap_indices_cache[key] = cached
        return cached

    def _link_overlap(self, pairs) -> None:
        """q[c1,c2] >= x[c1,t1] + x[c2,t2] - 1 for every overlapping pattern
        pair. Equation (12) in the paper.

        WHAT CHANGED HERE, AND WHAT DID NOT
        -----------------------------------
        Nothing about the formulation. The clause, its literals, the pairs it
        is emitted for and the order of emission are all exactly as before.
        What changed is that TimeAssignment.overlaps is a pure function of two
        frozen values, and it was being recomputed far more often than there
        are distinct value pairs: measured on the official instances, 20x on
        pu-cs-fal07, 437x on yach-fal17, 491x on wbg-fal10. The predicate is
        now interned and memoised, and the resulting overlapping index pairs
        are cached per pair of class signatures, so the 95-97% of option
        combinations that never overlap are no longer revisited for every class
        pair that shares a signature.

        EXACT DUPLICATE ELIMINATION
        ---------------------------
        This method is called twice: once over the student conflict pairs, once
        over the room-sharing pairs. A class pair in BOTH sets had its clauses
        emitted twice, identically. Each later exact duplicate is now skipped;
        the FIRST occurrence stays where it was and nothing is reordered.

        Why recording the PAIR is equivalent to recording each clause identity.
        A clause is (x[c1,i1].Not(), x[c2,i2].Not(), q[c1,c2]). The q variable
        is unique to the pair, so two different pairs can never produce the
        same clause; and within one pair the cached (i1, i2) list has distinct
        index positions, so no clause repeats inside a pair. Exact clause
        duplication therefore happens if and only if a pair is passed twice,
        and the clause list for that pair is byte-identical both times.
        Verified on the official instances: every duplicate group has size
        exactly two, the clause-level duplicate count equals the pair-level
        prediction exactly, and no duplicated clause belongs to a pair outside
        the intersection. Keying on the pair costs O(|pairs|) memory instead of
        O(|clauses|): on yach-fal17 the set holds 40,901 tuples (the union of
        10,852 conflict and 34,927 room pairs, 4,878 of them in both) where
        clause-level keys would be 4.9 million.

        Safe because these clauses carry NO enforcement literal: they are hard
        and unconditional, governed by no relaxable assumption key, so removing
        a duplicate cannot remove a distinct relaxation cause. Measured: zero
        of 600,595 / 87,476 / 1,616,546 / 5,691,963 overlap clauses are
        enforced on wbg-fal10, pu-cs-fal07, muni-fi-spr16, yach-fal17.

        A repeated clause is logically idempotent, so the feasible set is
        unchanged. What CAN change is CP-SAT's search path, and with it which of
        several equally valid infeasibility cores it returns. That is a
        solver-output reproducibility consequence, not a mathematical one, and
        it is recorded in docs/model-construction-performance.md.

        LIMITATION, stated plainly: this reduces predicate evaluation, loop
        overhead and the 13-35% of clauses that were redundant on the four
        instances that build. It does NOT change the number of DISTINCT clauses
        this formulation requires, which on the largest official instances is
        the binding problem. There the saving all but vanishes, because the
        duplicate set is the intersection of two pair sets of very unequal
        size: on agh-fis-spr17 about 151.6 million clauses emitted and about
        150.9 million distinct, a 0.44% reduction; on agh-fal17 about 507.5
        million and about 500.7 million, 1.35%. Those two figures come from a
        sampled census and are estimates; neither instance builds. This does
        not make them tractable and is not claimed to.
        """
        mode = self.overlap_encoding
        if mode == "arithmetic":
            # The signature/overlap caches are the pairwise path's own
            # machinery and are deliberately NOT built here: materialising
            # _overlap_indices is the memory cost the arithmetic encoding
            # exists to avoid.
            self._arith_prepare()
        elif mode == "hybrid":
            self._hybrid_prepare()
            self._intern_patterns()      # for the pairs the rule keeps pairwise
        else:
            self._intern_patterns()
        seen = self._overlap_pairs_emitted
        for pair in pairs:
            if pair in seen:
                continue                      # exact duplicate of an earlier
                                              # pass; first occurrence kept
            seen.add(pair)
            c1, c2 = pair
            if mode == "arithmetic":
                self._arith_link_pair(c1, c2)
            elif mode == "hybrid":
                self._hybrid_link_pair(c1, c2)
            else:
                self._emit_pairwise_pair(c1, c2)

    def _emit_pairwise_pair(self, c1: str, c2: str) -> None:
        """The reference pairwise emission for ONE pair, unchanged.

        Extracted verbatim so that 'pairwise' and the pairwise half of
        'hybrid' go through exactly the same code -- the clause, its literals
        and the emission order are identical either way, and there is no
        second implementation to drift.
        """
        m = self.m
        q = self.q[c1, c2]
        x1 = self.x
        index = self._overlap_indices(c1, c2)
        self._pairwise_pairs += 1
        self._pairwise_clauses += len(index)
        for i1, i2 in index:
            m.AddBoolOr([x1[c1, i1].Not(), x1[c2, i2].Not(), q])

    # ------------------------------------------------------------------
    # arithmetic overlap encoding (Phase 3F candidate F)
    # ------------------------------------------------------------------

    @staticmethod
    def _arith_bit(mask: str, index: int) -> bool:
        """Index `index` is active in this day/week bitmask string.

        MASKS ARE NOT PADDED. `_parse_time` stores the attribute verbatim, so a
        mask may be shorter OR longer than nrDays/nrWeeks, and
        `_mask_intersect` compares only `i < min(len(a), len(b))`. Treating an
        out-of-range index as inactive reproduces that truncation exactly: an
        index past the end of either mask cannot be active in both. Padding
        with ones, or indexing by nrDays, would both diverge.
        """
        return 0 <= index < len(mask) and mask[index] == "1"

    def _arith_prepare(self) -> None:
        """F1-F4: the per-class values the pair conditions are written over.

        For every class with at least one time option:

            s_c = sum_t start(t)  * x[c,t]                            (F1)
            e_c = sum_t end(t)    * x[c,t]                            (F2)
            D_c[d] = sum_{t : bit(days(t), d)}  x[c,t]                (F3)
            W_c[w] = sum_{t : bit(weeks(t), w)} x[c,t]                (F4)

        C1 asserts AddExactlyOne over x[c,.] whenever the class has options, so
        each right-hand side is a one-hot selection and these equalities make
        s_c, e_c, D_c and W_c FUNCTIONS of x -- which is what the Phase 3F
        projection argument rests on. The sums are plain linear equalities, not
        reified, so no big-M appears.

        D_c and W_c are created only for the indices some option of that class
        actually activates. An index no option activates would give a variable
        fixed at 0, and the pair constraint that mentions it could never bind;
        omitting it is exact, not an approximation.

        A class with NO time options gets nothing: it has no x variables, so
        F1-F4 would be equalities over empty sums. _arith_link_pair skips any
        pair touching such a class, which matches the pairwise path -- it emits
        no clause there either.
        """
        if self._arith_ready:
            return
        self._arith_ready = True
        for cid in self.inst.classes:
            self._arith_class_vars(cid)

    def _arith_class_vars(self, cid: str) -> bool:
        """Create F1-F4 for one class, once. Returns False for a class with no
        time options, which gets nothing (see _arith_link_pair).

        'arithmetic' mode calls this for every class up front, through
        _arith_prepare, so its emission order is unchanged. 'hybrid' calls it
        lazily, only for a class some pair actually encodes arithmetically, so
        a run in which the rule never chooses arithmetic creates no auxiliary
        at all.
        """
        if cid in self._arith_s:
            return True
        k = self.inst.classes[cid]
        if not k.times:
            return False
        m = self.m
        xs = [self.x[cid, ti] for ti in range(len(k.times))]
        starts = [t.start for t in k.times]
        ends = [t.start + t.length for t in k.times]
        s = m.NewIntVar(min(starts), max(starts), f"as[{cid}]")
        e = m.NewIntVar(min(ends), max(ends), f"ae[{cid}]")
        m.Add(s == sum(v * xv for v, xv in zip(starts, xs)))          # F1
        m.Add(e == sum(v * xv for v, xv in zip(ends, xs)))            # F2
        self._arith_s[cid] = s
        self._arith_e[cid] = e
        self._arith_span[cid] = (min(starts), max(ends))
        self._arith_class_aux += 2

        days: Dict[int, cp_model.IntVar] = {}
        for d in sorted({
            i for t in k.times for i in range(len(t.days))
            if self._arith_bit(t.days, i)
        }):
            v = m.NewBoolVar(f"ad[{cid},{d}]")
            m.Add(v == sum(
                xv for t, xv in zip(k.times, xs)
                if self._arith_bit(t.days, d)
            ))                                                        # F3
            days[d] = v
        weeks: Dict[int, cp_model.IntVar] = {}
        for w in sorted({
            i for t in k.times for i in range(len(t.weeks))
            if self._arith_bit(t.weeks, i)
        }):
            v = m.NewBoolVar(f"aw[{cid},{w}]")
            m.Add(v == sum(
                xv for t, xv in zip(k.times, xs)
                if self._arith_bit(t.weeks, w)
            ))                                                        # F4
            weeks[w] = v
        self._arith_day[cid] = days
        self._arith_week[cid] = weeks
        self._arith_class_aux += len(days) + len(weeks)
        self._arith_class_cons += 2 + len(days) + len(weeks)
        return True

    def _arith_link_pair(self, c1: str, c2: str) -> None:
        """F5-F9 for one pair: the same implication the pairwise clauses make.

            nsd + D_c1[d] + D_c2[d] <= 2        for each shared day d     (F5)
            nsw + W_c1[w] + W_c2[w] <= 2        for each shared week w    (F6)
            b12 => e_c1 <= s_c2                                          (F7)
            b21 => e_c2 <= s_c1                                          (F8)
            q[c1,c2] OR nsd OR nsw OR b12 OR b21                         (F9)

        WHAT THIS MEANS, AND WHAT IT DOES NOT
        -------------------------------------
        All four auxiliaries are ONE-SIDED in the same direction as q itself.
        F5 lets nsd be asserted only when no day is active in both classes; F6
        likewise for weeks; F7/F8 let b12/b21 be asserted only when the chosen
        intervals are separated. Nothing forces any of them ON. So F9 says: if
        q is 0, at least one non-overlap condition must hold -- i.e.

            overlap => q = 1

        exactly as the pairwise clause q >= x[c1,t1] + x[c2,t2] - 1 does. It is
        NOT q <=> overlap: a spuriously high q stays permitted here too, which
        is what keeps the two encodings interchangeable.

        Equivalence for the selected options t1, t2 (Phase 3F lemma): C1 makes
        s, e, D, W functions of x, so q is forced to 1 exactly when a day is
        shared AND a week is shared AND s2 < e1 AND s1 < e2 -- which is
        TimeAssignment.overlaps, conjunct for conjunct, including the
        truncation semantics carried by _arith_bit.

        THE THREE EXACT SHORT-CIRCUITS below emit nothing for a pair whose
        options cannot overlap under ANY selection. In each case some escape
        literal is assertable for every x, so F9 could never force q, and the
        pairwise path emits no clause either. They are exact, not heuristic,
        and they are not the Part 7 hybrid rule: no overlap counting happens
        here and no _overlap_indices cache is built.
        """
        m = self.m
        day1 = self._arith_day.get(c1)
        day2 = self._arith_day.get(c2)
        if day1 is None or day2 is None:
            self._skipped_pairs += 1
            return                       # a class with no time options
        common_days = sorted(set(day1) & set(day2))
        if not common_days:
            self._skipped_pairs += 1
            return                       # no day can ever be shared
        week1, week2 = self._arith_week[c1], self._arith_week[c2]
        common_weeks = sorted(set(week1) & set(week2))
        if not common_weeks:
            self._skipped_pairs += 1
            return                       # no week can ever be shared
        lo1, hi1 = self._arith_span[c1]
        lo2, hi2 = self._arith_span[c2]
        if hi1 <= lo2 or hi2 <= lo1:
            self._skipped_pairs += 1
            return                       # the slot ranges are always separated

        nsd = m.NewBoolVar(f"nsd[{c1},{c2}]")
        for d in common_days:
            m.Add(nsd + day1[d] + day2[d] <= 2)                           # F5
        nsw = m.NewBoolVar(f"nsw[{c1},{c2}]")
        for w in common_weeks:
            m.Add(nsw + week1[w] + week2[w] <= 2)                         # F6

        b12 = m.NewBoolVar(f"b12[{c1},{c2}]")
        b21 = m.NewBoolVar(f"b21[{c1},{c2}]")
        # Native CP-SAT reification. OnlyEnforceIf on a linear constraint is a
        # one-way implication (verified on ortools 9.15.6755: with the literal
        # false the inequality is not imposed, and a true inequality does not
        # force the literal), so no big-M term is needed and no converse is
        # introduced.
        m.Add(self._arith_e[c1] <= self._arith_s[c2]).OnlyEnforceIf(b12)   # F7
        m.Add(self._arith_e[c2] <= self._arith_s[c1]).OnlyEnforceIf(b21)   # F8

        m.AddBoolOr([self.q[c1, c2], nsd, nsw, b12, b21])                 # F9
        self._arith_pair_aux += 4
        self._arith_pair_cons += len(common_days) + len(common_weeks) + 3
        self._arith_pairs += 1

    # ------------------------------------------------------------------
    # hybrid: choose the cheaper EXACT encoding, per pair
    # ------------------------------------------------------------------

    #: Above this many option combinations for one pair, _overlap_indices is
    #: not consulted even to decide: the arithmetic form is taken. This bounds
    #: the selector's own work per pair and is the guard that stops the hybrid
    #: rule from re-creating the materialisation it exists to avoid.
    HYBRID_INDEX_COMBINATION_LIMIT = 100_000

    def _hybrid_prepare(self) -> None:
        """Per-class structural counts the selector needs. O(sum_c |T_c| x
        (|days mask| + |weeks mask|)) once, no option PAIRS touched."""
        if self._hyb_ready:
            return
        self._hyb_ready = True
        for cid, k in self.inst.classes.items():
            self._hyb_n_options[cid] = len(k.times)
            days: Dict[int, int] = {}
            weeks: Dict[int, int] = {}
            for t in k.times:
                for i in range(len(t.days)):
                    if t.days[i] == "1":
                        days[i] = days.get(i, 0) + 1
                for i in range(len(t.weeks)):
                    if t.weeks[i] == "1":
                        weeks[i] = weeks.get(i, 0) + 1
            self._hyb_day_count[cid] = days
            self._hyb_week_count[cid] = weeks
            if k.times:
                self._arith_span.setdefault(cid, (
                    min(t.start for t in k.times),
                    max(t.start + t.length for t in k.times),
                ))

    def _hybrid_link_pair(self, c1: str, c2: str) -> None:
        """Encode one pair with whichever of the two EXACT forms is cheaper.

        WHY THIS IS SOUND WITHOUT A NEW PROOF
        -------------------------------------
        There is no third encoding here. A pair is handed either to
        _emit_pairwise_pair (the reference clauses) or to _arith_link_pair (the
        Phase 3F decomposition), both already shown to force the same minimum q
        for every x. The Phase 3F projection argument is per pair and uses no
        property of any other pair -- each pair owns its own q and, in the
        arithmetic case, its own nsd/nsw/b12/b21 -- so composing the two
        choices pair by pair preserves the projection onto (x, y, z, Z, q).
        The rule below therefore affects model SIZE ONLY. A misjudged pair
        costs constraints, never correctness.

        THE RULE, in order, using only values computed before any constraint
        for this pair is emitted:

        1-4. The four cases where NEITHER form emits anything, detected
             exactly: a class with no time options; no day active in both
             classes; no week active in both; slot ranges that are separated
             under every selection. The pairwise cost is then exactly 0, so
             nothing is emitted and the pair is counted as skipped.
        5.   arithmetic cost = |common days| + |common weeks| + 3, which is
             exactly what _arith_link_pair emits (F5 per shared day, F6 per
             shared week, F7, F8, F9).
        6.   If |T_c1| x |T_c2| exceeds HYBRID_INDEX_COMBINATION_LIMIT, take
             arithmetic without further thought. This is the memory/time guard:
             it keeps the selector from inspecting a pair whose index list is
             the very thing the arithmetic form avoids.
        7.   Otherwise bound the pairwise cost from ABOVE, cheaply. An
             overlapping option combination must share a day and share a week,
             so with n1(d) = number of c1's options active on day d,

                 bound = min( |T_c1| x |T_c2|,
                              sum over shared d of n1(d) x n2(d),
                              sum over shared w of w1(w) x w2(w) )

             Each term counts every genuinely overlapping combination at least
             once, so the minimum is an upper bound. It is O(|shared days| +
             |shared weeks|) to evaluate and touches no option pair.
        8.   Choose arithmetic iff its cost is strictly below that bound; ties
             and anything unresolved go to the reference pairwise encoding.

        DETERMINISM. Every quantity above is a function of the pair alone,
        derived from sorted index keys and order-independent sums, so the
        choice cannot depend on dictionary iteration order or on
        PYTHONHASHSEED.

        NOT GUARANTEED MINIMAL. Step 7 bounds rather than counts, so the rule
        can keep a pair pairwise when arithmetic would have been smaller, or
        pick arithmetic when pairwise would have been. It is a size heuristic
        over two exact encodings, not an optimisation, and it is not described
        as one.

        MEMORY. _overlap_indices is consulted only for a pair whose bound is
        already below the arithmetic cost, hence below |shared days| +
        |shared weeks| + 3. The list that pair caches is therefore at most that
        long, so the pairwise index cache cannot grow large under this rule.
        """
        days1 = self._hyb_day_count.get(c1)
        days2 = self._hyb_day_count.get(c2)
        n1 = self._hyb_n_options.get(c1, 0)
        n2 = self._hyb_n_options.get(c2, 0)
        if not n1 or not n2:                                            # 1
            self._skipped_pairs += 1
            return
        shared_days = sorted(set(days1) & set(days2))                   # 2
        if not shared_days:
            self._skipped_pairs += 1
            return
        weeks1, weeks2 = self._hyb_week_count[c1], self._hyb_week_count[c2]
        shared_weeks = sorted(set(weeks1) & set(weeks2))                # 3
        if not shared_weeks:
            self._skipped_pairs += 1
            return
        lo1, hi1 = self._arith_span[c1]
        lo2, hi2 = self._arith_span[c2]
        if hi1 <= lo2 or hi2 <= lo1:                                    # 4
            self._skipped_pairs += 1
            return

        arith_cost = len(shared_days) + len(shared_weeks) + 3           # 5
        product = n1 * n2
        if product > self.HYBRID_INDEX_COMBINATION_LIMIT:               # 6
            self._est_arith += arith_cost
            self._arith_class_vars(c1)
            self._arith_class_vars(c2)
            self._arith_link_pair(c1, c2)
            return

        by_day = sum(days1[d] * days2[d] for d in shared_days)          # 7
        by_week = sum(weeks1[w] * weeks2[w] for w in shared_weeks)
        bound = min(product, by_day, by_week)

        if arith_cost < bound:                                          # 8
            self._est_arith += arith_cost
            self._arith_class_vars(c1)
            self._arith_class_vars(c2)
            self._arith_link_pair(c1, c2)
        else:
            self._est_pairwise += bound
            self._emit_pairwise_pair(c1, c2)

    def _room_sharing_pairs(self) -> Set[Tuple[str, str]]:
        inst = self.inst
        by_room: Dict[str, List[str]] = {}
        for cid, k in inst.classes.items():
            for ro in k.rooms:
                by_room.setdefault(ro.room_id, []).append(cid)
        out: Set[Tuple[str, str]] = set()
        for cids in by_room.values():
            cids = sorted(cids)
            for i in range(len(cids)):
                for j in range(i + 1, len(cids)):
                    out.add((cids[i], cids[j]))
        return out

    def _build_objective(self) -> None:
        """Weighted sum of time and room penalties. Distribution and student
        terms are omitted for now; they do not affect feasibility and so do not
        affect diagnosis, which is what we are measuring first."""
        inst, m = self.inst, self.m
        terms = []
        for cid, k in inst.classes.items():
            for ti, t in enumerate(k.times):
                if t.penalty:
                    terms.append(inst.weight_time * t.penalty * self.x[cid, ti])
            for ro in k.rooms:
                if ro.penalty:
                    terms.append(
                        inst.weight_room * ro.penalty * self.y[cid, ro.room_id]
                    )
        self.objective_terms = terms
        if terms:
            m.Minimize(sum(terms))

    # ------------------------------------------------------------------
    # solving
    # ------------------------------------------------------------------

    def solve(
        self,
        assume: Optional[Sequence[str]] = None,
        time_limit: float = 60.0,
        workers: int = 2,
        log: bool = False,
    ):
        """Solve under a set of asserted assumption keys.

        Returns (status_name, solver, core_keys). `core_keys` is non-empty only
        when the result is INFEASIBLE, and holds the relaxable constraint keys
        CP-SAT found sufficient to explain the infeasibility."""
        keys = list(self.relaxables) if assume is None else list(assume)

        # a fresh model copy is needed because assumptions are model state
        model = self.m.Clone()
        model.ClearAssumptions()
        model.AddAssumptions([self.assumption[k] for k in keys])

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit
        solver.parameters.num_search_workers = workers
        solver.parameters.log_search_progress = log

        status = solver.Solve(model)
        name = solver.StatusName(status)

        core_keys: List[str] = []
        if status == cp_model.INFEASIBLE:
            idx_to_key = {self.assumption[k].Index(): k for k in keys}
            for lit_index in solver.SufficientAssumptionsForInfeasibility():
                key = idx_to_key.get(lit_index)
                if key is not None:
                    core_keys.append(key)

        return name, solver, core_keys

    # ------------------------------------------------------------------

    def stats(self) -> Dict[str, int]:
        proto = self.m.Proto()
        by_family: Dict[str, int] = {f: 0 for f in ALL_FAMILIES}
        for r in self.relaxables.values():
            by_family[r.family] = by_family.get(r.family, 0) + 1
        out = {
            "variables": len(proto.variables),
            "constraints": len(proto.constraints),
            "x_vars": len(self.x),
            "y_vars": len(self.y),
            "z_vars": len(self.z),
            "q_vars": len(self.q),
            "relaxables": len(self.relaxables),
            # Overlap-encoding diagnostics. The three pair counters partition
            # the distinct pairs exactly:
            #     pairs_pairwise + pairs_arithmetic + pairs_skipped_exact
            #         == distinct_overlap_pairs
            # in every mode. 'skipped' means neither form emits anything
            # because the pair's options can never overlap.
            "distinct_overlap_pairs": len(self._overlap_pairs_emitted),
            "arith_class_aux_vars": self._arith_class_aux,
            "arith_pair_aux_vars": self._arith_pair_aux,
            "arith_class_constraints": self._arith_class_cons,
            "arith_pair_constraints": self._arith_pair_cons,
            "pairwise_overlap_clauses": self._pairwise_clauses,
            "overlap_constraints_total": (
                self._pairwise_clauses + self._arith_pair_cons
                + self._arith_class_cons
            ),
            "hybrid_pairwise_pairs": self._pairwise_pairs,
            "hybrid_arithmetic_pairs": self._arith_pairs,
            "hybrid_skipped_pairs": self._skipped_pairs,
            "hybrid_pairwise_estimated_constraints": self._est_pairwise,
            "hybrid_arithmetic_estimated_constraints": self._est_arith,
            "hybrid_estimated_total": self._est_pairwise + self._est_arith,
            "hybrid_actual_total": self._pairwise_clauses + self._arith_pair_cons,
            # retained names from Phase 3G Part 4
            "arith_pairs_encoded": self._arith_pairs,
            "arith_pairs_skipped_exact": self._skipped_pairs,
            "pairwise_pairs_encoded": self._pairwise_pairs,
        }
        out.update({f"relaxable_{k}": v for k, v in by_family.items()})
        return out
