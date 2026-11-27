"""
Equivalence tests for exact duplicate elimination in overlap-clause generation.

`_link_overlap` runs twice -- over the student conflict pairs, then over the
room-sharing pairs -- and a class pair in both sets had its clauses emitted
twice, identically. Those later duplicates are now skipped.

These tests establish, in order of strength:

  1. the new sequence equals the OLD sequence with later exact duplicates
     removed, first occurrences in place (not merely the same set);
  2. duplicates are removed only where a pair really is in both passes, and
     clause-level and pair-level notions of duplication coincide;
  3. the duplicated clauses carry no enforcement literal, so no relaxable
     provenance is lost;
  4. A and A and B and B and C has the same feasibility semantics as
     A and B and C, through real CP-SAT solves;
  5. the diagnosis pipeline still returns VALID relaxation sets -- which is a
     weaker and more honest requirement than returning the SAME ones, because
     the search path may change.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple

import pytest

from equitab_solver import mcs as mcs_mod
from equitab_solver.generate import GenConfig, generate
from equitab_solver.infeasibility import capacity_tighten
from equitab_solver.instance import parse_string
from equitab_solver.model import ALL_FAMILIES, JointModel


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def build_capturing_pairs(inst, **kwargs):
    """Build a model, recording the pair lists each _link_overlap pass got."""
    captured: List[List[Tuple[str, str]]] = []
    original = JointModel._link_overlap

    def spy(self, pairs):
        pairs = list(pairs)
        captured.append(pairs)
        return original(self, pairs)

    JointModel._link_overlap = spy
    try:
        jm = JointModel(inst, **kwargs)
    finally:
        JointModel._link_overlap = original
    return jm, captured


def emitted_overlap_sequence(jm) -> List[Tuple[str, str, int, int]]:
    """Decode the overlap clauses from the proto, in emission order.

    Asserts the shape of each: three literals, two negated x, one positive q,
    and no enforcement literal.
    """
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
        if len(negs) != 2 or len(poss) != 1 or poss[0] not in q_of:
            continue
        if not all(n in x_of for n in negs):
            continue
        assert len(c.enforcement_literal) == 0, "an overlap clause became conditional"
        (c1, i1), (c2, i2) = x_of[negs[0]], x_of[negs[1]]
        out.append((c1, c2, i1, i2))
    return out


def reference_with_duplicates(jm, captured) -> List[Tuple[str, str, int, int]]:
    """The Phase 3D behaviour: both passes emit, duplicates retained."""
    out = []
    for pairs in captured:
        for c1, c2 in pairs:
            for i1, i2 in jm._overlap_indices(c1, c2):
                out.append((c1, c2, i1, i2))
    return out


def drop_later_duplicates(seq):
    """The expected transformation: keep each clause's FIRST occurrence."""
    seen, out = set(), []
    for item in seq:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def synthetic(seed: int = 5, **over):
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
# 5. ordered equivalence
# ---------------------------------------------------------------------------

class TestOrderedDedupEquivalence:
    def test_sequence_equals_reference_with_later_duplicates_removed(self):
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        reference = reference_with_duplicates(jm, captured)
        expected = drop_later_duplicates(reference)
        actual = emitted_overlap_sequence(jm)
        assert actual == expected, "not the reference sequence minus later duplicates"
        assert len(reference) > len(expected), "fixture has no duplicates to remove"

    def test_first_occurrence_of_every_unique_clause_keeps_its_position(self):
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        reference = reference_with_duplicates(jm, captured)
        actual = emitted_overlap_sequence(jm)
        first_positions = {}
        for i, item in enumerate(reference):
            first_positions.setdefault(item, i)
        # the retained clauses must appear in increasing order of their
        # first position in the reference
        order = [first_positions[item] for item in actual]
        assert order == sorted(order)
        assert len(set(actual)) == len(actual), "a duplicate survived"

    def test_no_unique_clause_is_missing_and_none_is_invented(self):
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        reference = reference_with_duplicates(jm, captured)
        actual = emitted_overlap_sequence(jm)
        assert set(actual) == set(reference)

    def test_clauses_are_dropped_only_for_pairs_in_both_passes(self):
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        conflict, room = captured
        both = set(conflict) & set(room)
        assert both, "fixture does not exercise the duplicate case"
        reference = reference_with_duplicates(jm, captured)
        actual = emitted_overlap_sequence(jm)
        dropped = len(reference) - len(actual)
        predicted = sum(len(jm._overlap_indices(a, b)) for a, b in both)
        assert dropped == predicted
        # and nothing was dropped for a pair outside the intersection
        for pair in set(conflict) ^ set(room):
            n_emitted = sum(
                1 for c1, c2, _i1, _i2 in actual if (c1, c2) == pair
            )
            assert n_emitted == len(jm._overlap_indices(*pair))

    def test_dedup_bookkeeping_matches_the_pair_union(self):
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        union = set(captured[0]) | set(captured[1])
        assert jm._overlap_pairs_emitted == union

    def test_every_duplicate_group_had_size_exactly_two(self):
        """If a clause could appear three times the dedup logic would need to
        handle it; measurement says it cannot, and this pins that."""
        inst = synthetic()
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        from collections import Counter

        counts = Counter(reference_with_duplicates(jm, captured))
        assert set(counts.values()) <= {1, 2}

    def test_no_relaxable_provenance_is_attached_to_an_overlap_clause(self):
        inst = synthetic()
        jm, _ = build_capturing_pairs(inst, demand_granularity="course")
        # emitted_overlap_sequence asserts enforcement_literal == 0 on each
        seq = emitted_overlap_sequence(jm)
        assert seq
        assert set(r.family for r in jm.relaxables.values()) <= set(ALL_FAMILIES)
        # the relaxable literals are disjoint from the q and x variables
        relax_idx = {v.Index() for v in jm.assumption.values()}
        assert relax_idx.isdisjoint({v.Index() for v in jm.q.values()})
        assert relax_idx.isdisjoint({v.Index() for v in jm.x.values()})


# ---------------------------------------------------------------------------
# 6. mathematical equivalence, through real solves
# ---------------------------------------------------------------------------

def _xml(classes: List[str], requests: Dict[str, List[str]], rooms: List[str],
         times: Dict[str, List[Tuple[str, int]]], limit: int = 50,
         capacity: int = 50) -> str:
    root = ET.Element("problem", name="d", nrDays="5", nrWeeks="1",
                      slotsPerDay="288")
    ET.SubElement(root, "optimization", time="1", room="1",
                  distribution="1", student="1")
    rel = ET.SubElement(root, "rooms")
    for r in rooms:
        ET.SubElement(rel, "room", id=r, capacity=str(capacity))
    courses = ET.SubElement(root, "courses")
    for cid in classes:
        course = ET.SubElement(courses, "course", id=f"CO_{cid}")
        config = ET.SubElement(course, "config", id=f"CF_{cid}")
        subpart = ET.SubElement(config, "subpart", id=f"SP_{cid}")
        kl = ET.SubElement(subpart, "class", id=cid, limit=str(limit))
        for r in rooms:
            ET.SubElement(kl, "room", id=r, penalty="0")
        for days, start in times[cid]:
            ET.SubElement(kl, "time", days=days, start=str(start),
                          length="12", weeks="1", penalty="0")
    ET.SubElement(root, "distributions")
    students = ET.SubElement(root, "students")
    for sid, cids in requests.items():
        st = ET.SubElement(students, "student", id=sid)
        for cid in cids:
            ET.SubElement(st, "course", id=f"CO_{cid}")
    return ET.tostring(root, encoding="unicode")


class TestMathematicalEquivalence:
    """A and A and B and B and C vs A and B and C."""

    def test_a_feasible_instance_stays_feasible(self):
        jm = JointModel(synthetic(), demand_granularity="course")
        status, _s, core = jm.solve(time_limit=20.0, workers=2)
        assert status in ("OPTIMAL", "FEASIBLE")
        assert core == []

    def test_an_induced_infeasible_instance_stays_infeasible(self):
        inst = capacity_tighten(synthetic(), 0.2).instance
        status, _s, core = JointModel(
            inst, demand_granularity="course"
        ).solve(time_limit=20.0, workers=2)
        assert status == "INFEASIBLE"
        assert core

    def test_pure_conflict_pair_case_two_classes_one_student_one_room(self):
        """One shared room and one shared student: the pair is in both passes,
        so this is the duplicate case, and the clash must still bind."""
        inst = parse_string(_xml(
            ["A", "B"], {"S1": ["A", "B"]}, ["R1"],
            {"A": [("10000", 90)], "B": [("10000", 90)]},
        ))
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        assert ("A", "B") in set(captured[0]) & set(captured[1])
        seq = emitted_overlap_sequence(jm)
        assert len(seq) == 1 and len(set(seq)) == 1      # emitted once, not twice
        # both classes at the same time in the same room with a shared student
        # is still impossible
        status, _s, _c = jm.solve(time_limit=20.0, workers=2)
        assert status == "INFEASIBLE"

    def test_room_sharing_only_pair_is_untouched(self):
        """No shared student, so the pair is only in the room-sharing pass."""
        inst = parse_string(_xml(
            ["A", "B"], {"S1": ["A"], "S2": ["B"]}, ["R1"],
            {"A": [("10000", 90)], "B": [("10000", 90)]},
        ))
        jm, captured = build_capturing_pairs(inst, demand_granularity="course")
        conflict, room = captured
        assert ("A", "B") not in set(conflict)
        assert ("A", "B") in set(room)
        seq = emitted_overlap_sequence(jm)
        assert len(seq) == len(jm._overlap_indices("A", "B"))
        # one room, same single time, two classes: C8 makes this infeasible
        status, _s, _c = jm.solve(time_limit=20.0, workers=2)
        assert status == "INFEASIBLE"

    def test_a_pair_with_an_alternative_time_remains_feasible(self):
        inst = parse_string(_xml(
            ["A", "B"], {"S1": ["A", "B"]}, ["R1", "R2"],
            {"A": [("10000", 90), ("01000", 90)],
             "B": [("10000", 90), ("00100", 90)]},
        ))
        jm, _ = build_capturing_pairs(inst, demand_granularity="course")
        status, _s, core = jm.solve(time_limit=20.0, workers=2)
        assert status in ("OPTIMAL", "FEASIBLE")
        assert core == []


# ---------------------------------------------------------------------------
# 7. the diagnosis pipeline still returns VALID answers
# ---------------------------------------------------------------------------

class TestDiagnosisStillValid:
    """Not "the same MUS" -- "a valid MUS". The search path may change."""

    @pytest.fixture(scope="class")
    def infeasible(self):
        return capacity_tighten(synthetic(seed=3, n_courses=3,
                                          sections_per_course=2,
                                          n_students=12,
                                          courses_per_student=2,
                                          n_rooms=2, room_capacity=10,
                                          class_limit=10, n_periods=2), 0.4).instance

    def test_core_keys_are_all_known_relaxables_of_known_families(self, infeasible):
        jm = JointModel(infeasible, demand_granularity="course")
        status, _s, core = jm.solve(time_limit=25.0, workers=2)
        assert status == "INFEASIBLE"
        assert core
        for key in core:
            assert key in jm.relaxables
            assert jm.relaxables[key].family in ALL_FAMILIES

    def test_no_hard_overlap_clause_is_treated_as_relaxable(self, infeasible):
        jm = JointModel(infeasible, demand_granularity="course")
        _status, _s, core = jm.solve(time_limit=25.0, workers=2)
        q_idx = {v.Index() for v in jm.q.values()}
        x_idx = {v.Index() for v in jm.x.values()}
        for key in core:
            idx = jm.assumption[key].Index()
            assert idx not in q_idx and idx not in x_idx

    def test_generated_correction_sets_are_sufficient_and_minimal(self, infeasible):
        jm = JointModel(infeasible, demand_granularity="course")
        gen = mcs_mod.generate(jm, max_candidates=3, budget_seconds=40.0,
                               call_time_limit=12.0, workers=2, verify=True)
        assert gen.candidates, f"no candidate produced ({gen.stop_reason})"
        for cand in gen.candidates:
            # sufficiency: relaxing it really restores feasibility
            assume = [k for k in jm.relaxables if k not in set(cand.keys)]
            status, _s, _c = jm.solve(assume=assume, time_limit=20.0, workers=2)
            assert status in ("OPTIMAL", "FEASIBLE")
            assert cand.feasible
            # minimality, by the existing verification
            report = mcs_mod.verify_minimality(jm, list(cand.keys),
                                               time_limit=12.0, workers=2)
            assert report.verified
            assert report.minimal
            for key in cand.keys:
                assert jm.relaxables[key].family in ALL_FAMILIES

    def test_incidence_and_owa_remain_computable_and_sane(self, infeasible):
        from equitab_solver import equity as equity_mod
        from equitab_solver import incidence as incidence_mod
        from equitab_solver import solution as solution_mod

        jm = JointModel(infeasible, demand_granularity="course")
        gen = mcs_mod.generate(jm, max_candidates=1, budget_seconds=40.0,
                               call_time_limit=12.0, workers=2, verify=True)
        assert gen.candidates
        cand = gen.candidates[0]
        ev, _core = solution_mod.solve_and_evaluate(
            jm, relaxed_keys=list(cand.keys), time_limit=20.0, workers=2
        )
        assert ev.status in ("OPTIMAL", "FEASIBLE")
        inc = incidence_mod.compute(jm, ev)
        assert len(inc.values) == len(infeasible.students)
        assert all(v >= 0.0 for v in inc.values)
        eq = equity_mod.evaluate(inc.values, efficiency=ev.efficiency.total,
                                 lambda_value=0.5)
        assert eq.owa_value >= 0.0
        assert eq.worst_case_incidence == max(inc.values)
        assert eq.total_incidence == pytest.approx(sum(inc.values))
