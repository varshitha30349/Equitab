"""
Equivalence tests for the memoised overlap-clause generation in model.py.

The optimisation in `_link_overlap` is memoisation of an existing pure
predicate plus reuse of its exact results. These tests exist to prove that
claim rather than assert it, so they do not compare solver status: they decode
the clauses CP-SAT actually received and compare the ORDERED sequence against a
reference enumerator written here straight from the mathematical definition

    share_week  AND  share_day  AND  slot intervals intersect

without calling TimeAssignment.overlaps at all. Ordered equality matters
because the core CP-SAT returns for an infeasible model can depend on
constraint order.

The pair sequence is captured from the build itself rather than recomputed, so
these tests do not depend on set iteration order being reproducible. Making
that order deterministic is a separate decision and is deliberately not touched
here.

Since Phase 3E, `_link_overlap` skips a clause it has already emitted in an
earlier pass, keeping the FIRST occurrence at its original position. The
reference enumerator below is deliberately NOT changed to match: it still
enumerates every pair of every pass, duplicates included, straight from the
mathematical definition. The comparison applies `drop_later_duplicates` to the
reference instead, so the reference stays an independent statement of the
formulation and the deduplication rule is stated exactly once, here, where it
can be checked.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple

import pytest

from equitab_solver.generate import GenConfig, generate
from equitab_solver.infeasibility import capacity_tighten
from equitab_solver.instance import parse_string
from equitab_solver.model import ALL_FAMILIES, JointModel


# ---------------------------------------------------------------------------
# the reference definition, independent of the implementation under test
# ---------------------------------------------------------------------------

def _shares_bit(a: str, b: str) -> bool:
    return any(x == "1" and y == "1" for x, y in zip(a, b))


def reference_overlap(t1, t2) -> bool:
    """The rule as specified. Deliberately does not call t1.overlaps(t2)."""
    if not _shares_bit(t1.weeks, t2.weeks):
        return False
    if not _shares_bit(t1.days, t2.days):
        return False
    return (
        t1.start < t2.start + t2.length and t2.start < t1.start + t1.length
    )


def reference_sequence(inst, pair_lists) -> List[Tuple[str, str, int, int]]:
    """The ordered (c1, c2, i1, i2) sequence the formulation calls for."""
    out = []
    for pairs in pair_lists:
        for c1, c2 in pairs:
            for i1, t1 in enumerate(inst.classes[c1].times):
                for i2, t2 in enumerate(inst.classes[c2].times):
                    if reference_overlap(t1, t2):
                        out.append((c1, c2, i1, i2))
    return out


def drop_later_duplicates(seq):
    """Keep the FIRST occurrence of each clause, drop every later one.

    Order preserving: a surviving clause stays at the position its first
    occurrence had relative to the other survivors. Nothing is sorted.
    """
    seen = set()
    out = []
    for item in seq:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


# ---------------------------------------------------------------------------
# build helpers
# ---------------------------------------------------------------------------

def build_with_capture(inst, **kwargs):
    """Build a JointModel, capturing the pair sequence _link_overlap walked.

    The spy calls straight through, so the model built is the real one.
    """
    captured: List[List[Tuple[str, str]]] = []
    original = JointModel._link_overlap

    def spy(self, pairs):
        pairs = list(pairs)                 # freeze the order actually used
        captured.append(pairs)
        return original(self, pairs)

    JointModel._link_overlap = spy
    try:
        jm = JointModel(inst, **kwargs)
    finally:
        JointModel._link_overlap = original
    return jm, captured


def emitted_sequence(jm) -> List[Tuple[str, str, int, int]]:
    """Decode the overlap clauses out of the proto, in emission order."""
    proto = jm.m.Proto()
    x_of = {v.Index(): k for k, v in jm.x.items()}
    q_of = {v.Index(): k for k, v in jm.q.items()}
    out = []
    for c in proto.constraints:
        lits = list(c.bool_or.literals)
        if len(lits) != 3:
            continue
        negs = [-l - 1 for l in lits if l < 0]
        poss = [l for l in lits if l >= 0]
        if len(negs) != 2 or len(poss) != 1:
            continue
        if poss[0] not in q_of or not all(n in x_of for n in negs):
            continue
        (c1, i1), (c2, i2) = x_of[negs[0]], x_of[negs[1]]
        out.append((c1, c2, i1, i2))
    return out


def tiny_instance(seed: int = 5, **over):
    cfg = GenConfig(
        n_courses=over.pop("n_courses", 3),
        sections_per_course=over.pop("sections_per_course", 2),
        n_students=over.pop("n_students", 6),
        courses_per_student=over.pop("courses_per_student", 2),
        n_rooms=over.pop("n_rooms", 2),
        room_capacity=over.pop("room_capacity", 8),
        class_limit=over.pop("class_limit", 8),
        n_periods=over.pop("n_periods", 2),
        seed=seed,
        **over,
    )
    return parse_string(ET.tostring(generate(cfg), encoding="unicode"))


# ---------------------------------------------------------------------------
# 1-4. ordered clause equivalence, counts, variables
# ---------------------------------------------------------------------------

class TestOrderedClauseEquivalence:
    def test_emitted_sequence_matches_the_reference_exactly(self):
        inst = tiny_instance()
        jm, captured = build_with_capture(inst, demand_granularity="course")
        expected = drop_later_duplicates(reference_sequence(inst, captured))
        actual = emitted_sequence(jm)
        assert actual == expected, "clause ORDER or content diverged"
        assert len(actual) == len(expected)
        assert actual                       # the fixture must exercise the path

    def test_sequence_equality_holds_on_an_induced_infeasible_variant(self):
        inst = capacity_tighten(tiny_instance(), 0.4).instance
        jm, captured = build_with_capture(inst, demand_granularity="course")
        assert emitted_sequence(jm) == drop_later_duplicates(
            reference_sequence(inst, captured)
        )

    def test_sequence_equality_holds_at_student_granularity(self):
        inst = tiny_instance(seed=7)
        jm, captured = build_with_capture(inst, demand_granularity="student")
        assert emitted_sequence(jm) == drop_later_duplicates(
            reference_sequence(inst, captured)
        )

    def test_duplicate_emissions_are_removed_keeping_the_first(self):
        """A pair in both the conflict and room-sharing sets was emitted twice.

        Phase 3E emits such a clause once: the first occurrence is kept at its
        original position and the second is skipped. The clause, its literals
        and the pairs it is emitted for are otherwise unchanged, and no clause
        that occurred once is affected.
        """
        inst = tiny_instance()
        jm, captured = build_with_capture(inst, demand_granularity="course")
        actual = emitted_sequence(jm)
        reference = reference_sequence(inst, captured)

        # 1. the fixture genuinely exercises the duplicate case
        both = set(captured[0]) & set(captured[1])
        assert both, "fixture does not exercise the duplicate case"
        assert len(reference) > len(set(reference)), (
            "the reference must still enumerate the duplicates"
        )

        # 2. nothing is emitted twice any more
        assert len(actual) == len(set(actual))

        # 3. exactly the later duplicates are gone, in order
        assert actual == drop_later_duplicates(reference)

        # 4. the survivor of each duplicate is the FIRST occurrence, at its
        #    original position relative to the other survivors. Checked
        #    against the reference directly, not via the helper above: the
        #    index of first occurrence must increase strictly along `actual`.
        first_at = {}
        for i, clause in enumerate(reference):
            first_at.setdefault(clause, i)
        positions = [first_at[clause] for clause in actual]
        assert positions == sorted(positions)
        assert len(set(positions)) == len(positions)
        assert set(actual) == set(reference)

    def test_every_emitted_clause_is_genuinely_an_overlap(self):
        inst = tiny_instance()
        jm, _ = build_with_capture(inst, demand_granularity="course")
        for c1, c2, i1, i2 in emitted_sequence(jm):
            assert reference_overlap(
                inst.classes[c1].times[i1], inst.classes[c2].times[i2]
            )

    def test_model_shape_is_unchanged_by_memoisation(self):
        inst = tiny_instance()
        jm, _ = build_with_capture(inst, demand_granularity="course")
        proto = jm.m.Proto()
        stats = jm.stats()
        # variables and constraints are counted, not merely sampled
        assert stats["variables"] == len(proto.variables)
        assert stats["constraints"] == len(proto.constraints)
        assert stats["x_vars"] == len(jm.x)
        assert stats["y_vars"] == len(jm.y)
        assert stats["z_vars"] == len(jm.z)
        assert stats["q_vars"] == len(jm.q)
        # relaxable families are exactly the four declared ones
        assert set(r.family for r in jm.relaxables.values()) <= set(ALL_FAMILIES)
        assert stats["relaxables"] == len(jm.relaxables)

    def test_objective_is_untouched(self):
        inst = tiny_instance()
        jm, _ = build_with_capture(inst, demand_granularity="course")
        proto = jm.m.Proto()
        # the objective is the instance's own time and room penalties only
        coeffs = list(proto.objective.coeffs)
        var_idx = list(proto.objective.vars)
        rebuilt = {}
        for v, c in zip(var_idx, coeffs):
            rebuilt[v] = c
        expected = {}
        for cid, k in inst.classes.items():
            for ti, t in enumerate(k.times):
                if t.penalty:
                    expected[jm.x[cid, ti].Index()] = (
                        expected.get(jm.x[cid, ti].Index(), 0)
                        + inst.weight_time * t.penalty
                    )
            for ro in k.rooms:
                if ro.penalty:
                    key = jm.y[cid, ro.room_id].Index()
                    expected[key] = (
                        expected.get(key, 0) + inst.weight_room * ro.penalty
                    )
        assert rebuilt == expected

    def test_solved_semantics_feasible_and_infeasible(self):
        feasible = tiny_instance()
        jm = JointModel(feasible, demand_granularity="course")
        status, _solver, core = jm.solve(time_limit=20.0, workers=2)
        assert status in ("OPTIMAL", "FEASIBLE")
        assert core == []

        infeasible = capacity_tighten(tiny_instance(), 0.2).instance
        jm2 = JointModel(infeasible, demand_granularity="course")
        status2, _s2, core2 = jm2.solve(time_limit=20.0, workers=2)
        assert status2 == "INFEASIBLE"
        assert core2, "an infeasible model must return a non-empty core"


# ---------------------------------------------------------------------------
# 5. the cache key must not collide
# ---------------------------------------------------------------------------

def _xml(classes: Dict[str, List[Tuple[str, int, int, str]]]) -> str:
    """Minimal instance with hand-written time options per class.

    Each option is (days, start, length, weeks).
    """
    root = ET.Element(
        "problem", name="k", nrDays="5", nrWeeks="2", slotsPerDay="288"
    )
    ET.SubElement(
        root, "optimization", time="1", room="1", distribution="1", student="1"
    )
    rooms = ET.SubElement(root, "rooms")
    ET.SubElement(rooms, "room", id="R1", capacity="30")
    courses = ET.SubElement(root, "courses")
    for cid, opts in classes.items():
        course = ET.SubElement(courses, "course", id=f"CO_{cid}")
        config = ET.SubElement(course, "config", id=f"CF_{cid}")
        subpart = ET.SubElement(config, "subpart", id=f"SP_{cid}")
        kl = ET.SubElement(subpart, "class", id=cid, limit="30")
        ET.SubElement(kl, "room", id="R1", penalty="0")
        for days, start, length, weeks in opts:
            ET.SubElement(
                kl, "time", days=days, start=str(start),
                length=str(length), weeks=weeks, penalty="0",
            )
    ET.SubElement(root, "distributions")
    students = ET.SubElement(root, "students")
    st = ET.SubElement(students, "student", id="S1")
    for cid in classes:
        ET.SubElement(st, "course", id=f"CO_{cid}")
    return ET.tostring(root, encoding="unicode")


class TestCacheKeyCannotCollide:
    """Two genuinely different option lists must never share an overlap list."""

    def _model(self, classes):
        return JointModel(parse_string(_xml(classes)), demand_granularity="course")

    def test_same_first_option_different_later_options(self):
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
            "B": [("10000", 90, 12, "11"), ("00100", 90, 12, "11")],
        })
        assert jm._class_signature["A"] != jm._class_signature["B"]

    def test_same_option_count_different_values(self):
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
            "B": [("00010", 90, 12, "11"), ("00001", 90, 12, "11")],
        })
        assert jm._class_signature["A"] != jm._class_signature["B"]
        assert len(jm._class_signature["A"]) == len(jm._class_signature["B"])

    def test_same_days_and_weeks_but_different_slots(self):
        jm = self._model({
            "A": [("10000", 90, 12, "11")],
            "B": [("10000", 200, 12, "11")],
        })
        assert jm._class_signature["A"] != jm._class_signature["B"]
        # and the overlap answer genuinely differs for the two
        a = jm._class_signature["A"][0]
        b = jm._class_signature["B"][0]
        assert jm._overlaps_by_id(a, a) is True
        assert jm._overlaps_by_id(a, b) is False

    def test_same_days_and_slots_but_different_weeks(self):
        jm = self._model({
            "A": [("10000", 90, 12, "10")],
            "B": [("10000", 90, 12, "01")],
        })
        assert jm._class_signature["A"] != jm._class_signature["B"]
        a, b = jm._class_signature["A"][0], jm._class_signature["B"][0]
        assert jm._overlaps_by_id(a, b) is False

    def test_option_order_is_part_of_the_signature(self):
        """Reordered options are a different signature: the cached list is
        indexed by position, so reusing it across orders would mislabel the
        clauses."""
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
            "B": [("01000", 90, 12, "11"), ("10000", 90, 12, "11")],
        })
        assert jm._class_signature["A"] != jm._class_signature["B"]

    def test_identical_option_lists_do_share_a_signature(self):
        """The reuse the optimisation depends on, confirmed to happen."""
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
            "B": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
        })
        assert jm._class_signature["A"] == jm._class_signature["B"]

    def test_interning_is_a_bijection_with_distinct_values(self):
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 90, 12, "11")],
            "B": [("10000", 90, 12, "11"), ("00100", 90, 12, "11")],
        })
        ids = jm._pattern_id
        assert len(set(ids.values())) == len(ids)
        assert sorted(ids.values()) == list(range(len(ids)))
        for value, pid in ids.items():
            assert jm._patterns_by_id[pid] == value

    def test_memo_agrees_with_the_reference_on_every_interned_pair(self):
        jm = self._model({
            "A": [("10000", 90, 12, "11"), ("01000", 102, 12, "10")],
            "B": [("10000", 96, 12, "11"), ("00100", 90, 12, "01")],
            "C": [("11000", 90, 24, "11")],
        })
        patterns = jm._patterns_by_id
        for i, p1 in enumerate(patterns):
            for j, p2 in enumerate(patterns):
                assert jm._overlaps_by_id(i, j) == reference_overlap(p1, p2)

    def test_cache_is_consulted_rather_than_rebuilt(self):
        inst = tiny_instance()
        jm, captured = build_with_capture(inst, demand_granularity="course")
        n_pairs = sum(len(p) for p in captured)
        assert len(jm._overlap_indices_cache) <= n_pairs
        # reuse really happened on this fixture
        assert len(jm._overlap_indices_cache) < n_pairs
