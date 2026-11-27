"""
Equivalence tests for the student-eligibility indexing in the student-clash
constraint generation.

The change avoids evaluating (pair, student) combinations that cannot produce a
constraint. It is not a new clash formulation, an aggregation or a relaxation.
These tests prove that by reproducing the ORIGINAL loop's condition

    for (c1, c2) in pairs:
        for sid in inst.students:
            if (sid, c1) in z and (sid, c2) in z:
                emit  z[sid,c1] + z[sid,c2] + q[c1,c2] <= 2

as a reference inside the test, running it over the SAME pair sequence the
build used, and comparing the ordered result against the clauses CP-SAT
actually received.

The pair sequence is captured from the build rather than recomputed, so these
tests do not depend on set iteration order being reproducible. Pair ordering is
deliberately not touched in this phase.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Dict, List, Tuple

import pytest

from equitab_solver.generate import GenConfig, generate
from equitab_solver.infeasibility import capacity_tighten
from equitab_solver.instance import parse_string
from equitab_solver.model import JointModel


# ---------------------------------------------------------------------------
# capture and decode
# ---------------------------------------------------------------------------

def build_with_captured_pairs(inst, **kwargs):
    """Build a JointModel, recording the pair sequence the clash loop walked.

    The clash loop consumes the same `pairs` object `_link_overlap` is given
    first, so spying on `_link_overlap` captures it without touching the clash
    code path at all.
    """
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
    # captured[0] is the student conflict-pair set, which the clash loop uses
    return jm, captured[0]


def reference_clash_sequence(inst, jm, pairs) -> List[Tuple[str, str, str]]:
    """The original loop's condition and order, reproduced exactly."""
    out = []
    for (c1, c2) in pairs:
        for sid in inst.students:
            if (sid, c1) in jm.z and (sid, c2) in jm.z:
                out.append((c1, c2, sid))
    return out


def emitted_clash_sequence(jm) -> List[Tuple[str, str, str]]:
    """Decode z[s,c1] + z[s,c2] + q[c1,c2] <= 2 out of the proto, in order.

    Also asserts the shape of every such constraint: three terms, all unit
    coefficients, upper bound 2, no enforcement literal.
    """
    proto = jm.m.Proto()
    z_of = {v.Index(): k for k, v in jm.z.items()}
    q_of = {v.Index(): k for k, v in jm.q.items()}
    out = []
    for c in proto.constraints:
        lin = c.linear
        if len(lin.vars) != 3:
            continue
        idx = list(lin.vars)
        coeffs = list(lin.coeffs)
        zs = [i for i in idx if i in z_of]
        qs = [i for i in idx if i in q_of]
        if len(zs) != 2 or len(qs) != 1:
            continue
        assert coeffs == [1, 1, 1], f"coefficients changed: {coeffs}"
        assert list(lin.domain)[-1] == 2, f"bound changed: {list(lin.domain)}"
        assert len(c.enforcement_literal) == 0, "a clash constraint became conditional"
        (s1, cls1), (s2, cls2) = z_of[zs[0]], z_of[zs[1]]
        assert s1 == s2, "the two z variables belong to different students"
        qc1, qc2 = q_of[qs[0]]
        assert {cls1, cls2} == {qc1, qc2}, "z classes and q pair disagree"
        out.append((qc1, qc2, s1))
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
# 4. ordered equivalence
# ---------------------------------------------------------------------------

class TestOrderedClashEquivalence:
    def test_emitted_sequence_matches_the_original_loop_exactly(self):
        inst = synthetic()
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        expected = reference_clash_sequence(inst, jm, pairs)
        actual = emitted_clash_sequence(jm)
        assert actual == expected, "clash constraint ORDER or content diverged"
        assert len(actual) == len(expected)
        assert actual, "the fixture must exercise the clash path"

    def test_ordered_equivalence_on_a_larger_student_body(self):
        inst = synthetic(seed=11, n_courses=5, sections_per_course=2,
                         n_students=40, courses_per_student=3, n_rooms=3,
                         room_capacity=18, class_limit=18, n_periods=3)
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        assert emitted_clash_sequence(jm) == reference_clash_sequence(inst, jm, pairs)

    def test_ordered_equivalence_on_an_induced_infeasible_variant(self):
        inst = capacity_tighten(synthetic(), 0.4).instance
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        assert emitted_clash_sequence(jm) == reference_clash_sequence(inst, jm, pairs)

    def test_ordered_equivalence_at_student_granularity(self):
        inst = synthetic(seed=7)
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="student")
        assert emitted_clash_sequence(jm) == reference_clash_sequence(inst, jm, pairs)

    def test_students_appear_in_instance_student_order_within_each_pair(self):
        inst = synthetic(seed=11, n_students=40, courses_per_student=3,
                         n_courses=5, n_periods=3)
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        rank = {sid: i for i, sid in enumerate(inst.students)}
        seq = emitted_clash_sequence(jm)
        by_pair: Dict[Tuple[str, str], List[int]] = {}
        for c1, c2, sid in seq:
            by_pair.setdefault((c1, c2), []).append(rank[sid])
        assert by_pair
        for pair, ranks in by_pair.items():
            assert ranks == sorted(ranks), f"student order broken for {pair}"

    def test_hard_clash_false_emits_nothing(self):
        """The hard_clash switch is untouched."""
        inst = synthetic()
        jm = JointModel(inst, hard_clash=False, demand_granularity="course")
        assert emitted_clash_sequence(jm) == []

    def test_solved_semantics_unchanged(self):
        feasible = synthetic()
        status, _s, core = JointModel(
            feasible, demand_granularity="course"
        ).solve(time_limit=20.0, workers=2)
        assert status in ("OPTIMAL", "FEASIBLE")
        assert core == []

        infeasible = capacity_tighten(synthetic(), 0.2).instance
        status2, _s2, core2 = JointModel(
            infeasible, demand_granularity="course"
        ).solve(time_limit=20.0, workers=2)
        assert status2 == "INFEASIBLE"
        assert core2


# ---------------------------------------------------------------------------
# 6. the index itself
# ---------------------------------------------------------------------------

class TestStudentIndex:
    def test_index_contains_exactly_the_students_with_a_z_variable(self):
        inst = synthetic(seed=11, n_students=40, courses_per_student=3,
                         n_courses=5, n_periods=3)
        jm = JointModel(inst, demand_granularity="course")
        ordered, member = jm._student_index()
        for cid in inst.classes:
            expected = {s for s in inst.students if (s, cid) in jm.z}
            assert set(ordered.get(cid, [])) == expected
            assert member.get(cid, frozenset()) == frozenset(expected)
            assert len(ordered.get(cid, [])) == len(expected), "duplicate entry"

    def test_index_lists_are_subsequences_of_instance_student_order(self):
        inst = synthetic(seed=11, n_students=40, courses_per_student=3,
                         n_courses=5, n_periods=3)
        jm = JointModel(inst, demand_granularity="course")
        ordered, _ = jm._student_index()
        rank = {sid: i for i, sid in enumerate(inst.students)}
        for cid, sids in ordered.items():
            ranks = [rank[s] for s in sids]
            assert ranks == sorted(ranks), f"{cid} is not in instance order"

    def test_pairwise_eligibility_equals_the_set_intersection(self):
        inst = synthetic(seed=11, n_students=40, courses_per_student=3,
                         n_courses=5, n_periods=3)
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        ordered, member = jm._student_index()
        for c1, c2 in pairs:
            a = set(ordered.get(c1, []))
            b = set(ordered.get(c2, []))
            direct = {s for s in inst.students
                      if (s, c1) in jm.z and (s, c2) in jm.z}
            assert a & b == direct
            assert (member.get(c1, frozenset()) & member.get(c2, frozenset())) == direct

    def test_index_is_cached_and_idempotent(self):
        jm = JointModel(synthetic(), demand_granularity="course")
        a1, b1 = jm._student_index()
        a2, b2 = jm._student_index()
        assert a1 is a2 and b1 is b2

    def test_filtering_either_side_gives_the_same_order(self):
        """The implementation filters whichever list is shorter; both choices
        must yield the identical ordered result."""
        inst = synthetic(seed=11, n_students=40, courses_per_student=3,
                         n_courses=5, n_periods=3)
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        ordered, member = jm._student_index()
        checked = 0
        for c1, c2 in pairs:
            a, b = ordered.get(c1, []), ordered.get(c2, [])
            if not a or not b:
                continue
            from_a = [s for s in a if s in member[c2]]
            from_b = [s for s in b if s in member[c1]]
            assert from_a == from_b
            checked += 1
        assert checked, "no pair exercised both directions"


# ---------------------------------------------------------------------------
# 5. edge cases, on hand-built instances
# ---------------------------------------------------------------------------

def _xml(class_times: Dict[str, int], requests: Dict[str, List[str]]) -> str:
    """One course per class id, `requests` maps student id -> class ids.

    Every class is given the SAME single time option, so every co-eligible
    class pair genuinely conflicts and the clash path is exercised.
    """
    root = ET.Element("problem", name="e", nrDays="5", nrWeeks="1",
                      slotsPerDay="288")
    ET.SubElement(root, "optimization", time="1", room="1",
                  distribution="1", student="1")
    rooms = ET.SubElement(root, "rooms")
    ET.SubElement(rooms, "room", id="R1", capacity="50")
    courses = ET.SubElement(root, "courses")
    for cid in class_times:
        course = ET.SubElement(courses, "course", id=f"CO_{cid}")
        config = ET.SubElement(course, "config", id=f"CF_{cid}")
        subpart = ET.SubElement(config, "subpart", id=f"SP_{cid}")
        kl = ET.SubElement(subpart, "class", id=cid, limit="50")
        ET.SubElement(kl, "room", id="R1", penalty="0")
        ET.SubElement(kl, "time", days="10000", start="90", length="12",
                      weeks="1", penalty="0")
    ET.SubElement(root, "distributions")
    students = ET.SubElement(root, "students")
    for sid, cids in requests.items():
        st = ET.SubElement(students, "student", id=sid)
        for cid in cids:
            ET.SubElement(st, "course", id=f"CO_{cid}")
    return ET.tostring(root, encoding="unicode")


def _edge(requests: Dict[str, List[str]], classes=("A", "B")):
    inst = parse_string(_xml({c: 1 for c in classes}, requests))
    jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
    expected = reference_clash_sequence(inst, jm, pairs)
    actual = emitted_clash_sequence(jm)
    assert actual == expected
    return inst, jm, actual


class TestEdgeCases:
    def test_1_no_student_requests_either_class(self):
        _i, _jm, seq = _edge({"S1": [], "S2": []})
        assert seq == []

    def test_2_students_request_only_c1(self):
        _i, _jm, seq = _edge({"S1": ["A"], "S2": ["A"]})
        assert seq == []

    def test_3_students_request_only_c2(self):
        _i, _jm, seq = _edge({"S1": ["B"], "S2": ["B"]})
        assert seq == []

    def test_4_no_student_requests_both(self):
        _i, _jm, seq = _edge({"S1": ["A"], "S2": ["B"]})
        assert seq == []

    def test_5_exactly_one_student_requests_both(self):
        _i, _jm, seq = _edge({"S1": ["A", "B"], "S2": ["A"], "S3": ["B"]})
        assert [s for _c1, _c2, s in seq] == ["S1"]

    def test_6_all_students_request_both(self):
        _i, _jm, seq = _edge({"S1": ["A", "B"], "S2": ["A", "B"],
                              "S3": ["A", "B"]})
        assert [s for _c1, _c2, s in seq] == ["S1", "S2", "S3"]

    def test_7_multiple_students_request_both_interleaved(self):
        _i, _jm, seq = _edge({
            "S1": ["A"], "S2": ["A", "B"], "S3": ["B"],
            "S4": ["A", "B"], "S5": [],
        })
        assert [s for _c1, _c2, s in seq] == ["S2", "S4"]

    def test_8_repeated_course_request_for_the_same_student(self):
        """The parser keeps a repeated <course> entry; eligibility is a set, so
        the constraint must still be emitted once."""
        inst = parse_string(_xml({"A": 1, "B": 1},
                                 {"S1": ["A", "B", "A"], "S2": ["A", "B"]}))
        assert inst.students["S1"].course_ids.count("CO_A") == 2
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        actual = emitted_clash_sequence(jm)
        assert actual == reference_clash_sequence(inst, jm, pairs)
        per_pair: Dict[Tuple[str, str], List[str]] = {}
        for c1, c2, sid in actual:
            per_pair.setdefault((c1, c2), []).append(sid)
        for pair, sids in per_pair.items():
            assert len(sids) == len(set(sids)), f"duplicate emission for {pair}"

    def test_9_classes_with_different_student_populations(self):
        _i, _jm, seq = _edge({
            "S1": ["A"], "S2": ["A"], "S3": ["A", "B"],
            "S4": ["B"], "S5": ["B"], "S6": ["B"],
        })
        assert [s for _c1, _c2, s in seq] == ["S3"]

    def test_10_multiple_conflict_pairs_sharing_classes(self):
        inst = parse_string(_xml(
            {"A": 1, "B": 1, "C": 1},
            {"S1": ["A", "B", "C"], "S2": ["A", "B"], "S3": ["B", "C"],
             "S4": ["A"], "S5": []},
        ))
        jm, pairs = build_with_captured_pairs(inst, demand_granularity="course")
        actual = emitted_clash_sequence(jm)
        assert actual == reference_clash_sequence(inst, jm, pairs)
        per_pair: Dict[Tuple[str, str], set] = {}
        for c1, c2, sid in actual:
            per_pair.setdefault((c1, c2), set()).add(sid)
        assert len(per_pair) == 3                      # AB, AC, BC
        assert per_pair[("A", "B")] == {"S1", "S2"}
        assert per_pair[("A", "C")] == {"S1"}
        assert per_pair[("B", "C")] == {"S1", "S3"}
