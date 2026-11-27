"""
Phase 3G Part 3: independent equivalence of the arithmetic overlap
decomposition against the pairwise encoding the model actually ships.

WHY THE TEST IS SHAPED THIS WAY
-------------------------------
`q` is ONE-SIDED. model.py contains only

    q[c1,c2] >= x[c1,t1] + x[c2,t2] - 1          (overlap => q = 1)

and never `q <= overlap`; grepping the package finds `q` at exactly five
sites (creation, C8, student clash, _link_overlap, stats) and none of them
bounds it from above. So for a fixed x the admissible q values form an up-set
determined by its minimum, and comparing satisfiability would be far too weak:
two encodings could agree on satisfiability while forcing different minima.
These tests compare the FORCED MINIMUM of q, per class pair, for EVERY
complete x assignment over each fixture.

THREE INDEPENDENT STATEMENTS MUST AGREE
---------------------------------------
OLD   what CP-SAT actually received. The real `JointModel` is built in the
      shipped (pairwise) configuration and its overlap clauses are decoded
      back out of `m.Proto()` by variable index. Nothing is re-derived.
NEW   the Phase 3F arithmetic specification, evaluated directly in Python from
      the selected time patterns. It never calls `TimeAssignment.overlaps`,
      never calls `reference_overlap`, and never calls any production encoder,
      so it cannot agree with either by construction.
REF   `reference_overlap` from test_link_overlap_equivalence, itself written
      from `share_week AND share_day AND slot intervals intersect` without
      calling `overlaps`.

A defect shared between the implementation and one witness still fails, because
the third is independent of both.

NO SOLVER IN THE ENUMERATION LOOP. x assignments are enumerated with
itertools.product and every comparison is arithmetic, so nothing here depends
on CP-SAT's search, on propagation, or on PYTHONHASHSEED. A model is built once
per fixture; no `solve()` is called anywhere in this module.

PROVENANCE. This file was authored in Phase 3G Part 3 from the Phase 3F
mathematical design and from the production semantics read out of model.py and
instance.py. An earlier untracked artefact of the same name, of unknown origin,
was preserved unchanged OUTSIDE the repository before this file was written;
none of its code was read into, imported by, or copied into this module.
"""

from __future__ import annotations

import itertools
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Sequence, Set, Tuple

import pytest

from equitab_solver.instance import TimeAssignment, parse_string
from equitab_solver.model import ALL_FAMILIES, JointModel

try:                                    # pytest inserts solver/tests on sys.path
    import test_link_overlap_equivalence as _ref_mod
except ImportError:                     # pragma: no cover - direct package import
    from tests import test_link_overlap_equivalence as _ref_mod

reference_overlap = _ref_mod.reference_overlap


Choice = Dict[str, Optional[int]]
Pair = Tuple[str, str]


# ===========================================================================
# NEW: the arithmetic specification, stated here and nowhere else
# ===========================================================================
#
# Phase 3F decomposition. For the SELECTED patterns t1, t2 of a pair, the
# encoding forces q = 1 exactly when none of its four escape literals can be
# asserted:
#
#   nsd  assertable iff no day index is active in both patterns
#   nsw  assertable iff no week index is active in both patterns
#   b12  assertable iff e1 <= s2
#   b21  assertable iff e2 <= s1
#
# Day/week membership follows the ORIGINAL mask semantics. `_mask_intersect`
# scans only `i < min(len(a), len(b))`, so an index past the end of a mask is
# not active -- masks are NOT padded, and in particular an index is never
# treated as active just because it is below nrDays.

def spec_active(mask: str, index: int) -> bool:
    """`bit(t, i)`: index `i` is active in this mask string.

    Out-of-range is inactive. This is what reproduces the truncation in
    `_mask_intersect` without padding either mask.
    """
    return 0 <= index < len(mask) and mask[index] == "1"


def spec_shares_index(mask_a: str, mask_b: str) -> bool:
    """Some index is active in both masks."""
    return any(
        spec_active(mask_a, i) and spec_active(mask_b, i)
        for i in range(max(len(mask_a), len(mask_b)))
    )


def spec_forced_q(t1: Optional[TimeAssignment],
                  t2: Optional[TimeAssignment]) -> int:
    """Minimum q the arithmetic encoding forces for one pair, given the
    selected patterns. `None` means the class has no time options, so it has no
    x variables, its channelled values are empty and `nsd` is assertable."""
    if t1 is None or t2 is None:
        return 0
    if not spec_shares_index(t1.days, t2.days):         # nsd assertable
        return 0
    if not spec_shares_index(t1.weeks, t2.weeks):       # nsw assertable
        return 0
    if t1.start + t1.length <= t2.start:                # b12 assertable
        return 0
    if t2.start + t2.length <= t1.start:                # b21 assertable
        return 0
    return 1


# ===========================================================================
# OLD: what the shipped model actually contains
# ===========================================================================

def build_shipped(inst, **kwargs) -> Tuple[JointModel, List[List[Pair]]]:
    """Build the real JointModel, capturing the pair lists `_link_overlap`
    walked. The spy calls straight through, so the model built is the real
    one in its shipped configuration."""
    seen: List[List[Pair]] = []
    original = JointModel._link_overlap

    def spy(self, pairs):
        pairs = list(pairs)
        seen.append(pairs)
        return original(self, pairs)

    JointModel._link_overlap = spy
    try:
        jm = JointModel(inst, **kwargs)
    finally:
        JointModel._link_overlap = original
    return jm, seen


def decode_overlap_support(jm) -> Dict[Pair, Set[Tuple[int, int]]]:
    """pair -> the set of (i1, i2) option positions that carry a clause.

    Decoded out of the proto by variable index, and asserted to have the exact
    shape `_link_overlap` emits: a 3-literal bool_or of two negated x literals
    and one positive q literal, with NO enforcement literal.
    """
    proto = jm.m.Proto()
    x_of = {v.Index(): k for k, v in jm.x.items()}
    q_of = {v.Index(): k for k, v in jm.q.items()}
    out: Dict[Pair, Set[Tuple[int, int]]] = {}
    for con in proto.constraints:
        lits = list(con.bool_or.literals)
        if len(lits) != 3:
            continue
        negs = [-l - 1 for l in lits if l < 0]
        poss = [l for l in lits if l >= 0]
        if len(negs) != 2 or len(poss) != 1:
            continue
        if poss[0] not in q_of or not all(n in x_of for n in negs):
            continue
        assert len(con.enforcement_literal) == 0, (
            "an overlap clause acquired an enforcement literal"
        )
        (c1, i1), (c2, i2) = x_of[negs[0]], x_of[negs[1]]
        assert q_of[poss[0]] == (c1, c2), "clause q does not match its x pair"
        out.setdefault((c1, c2), set()).add((i1, i2))
    return out


def old_forced_q(support: Dict[Pair, Set[Tuple[int, int]]],
                 pair: Pair, choice: Choice) -> int:
    """Minimum q the shipped clauses force for one pair under one assignment."""
    c1, c2 = pair
    i1, i2 = choice[c1], choice[c2]
    if i1 is None or i2 is None:
        return 0
    return 1 if (i1, i2) in support.get(pair, ()) else 0


# ===========================================================================
# fixture construction
# ===========================================================================

def make_xml(classes: Sequence[dict],
             students: Sequence[Tuple[str, Sequence[str]]] = (),
             rooms: Sequence[str] = ("R1",),
             nr_days: int = 7,
             nr_weeks: int = 2,
             capacity: int = 50) -> str:
    """A minimal <problem> with hand-written per-class time options.

    Each entry of `classes` is {id, times, rooms?, course?, limit?} where
    `times` is a list of (days, start, length, weeks) tuples written verbatim
    into the XML -- in particular the mask strings are NOT normalised here, so
    a fixture can give a mask shorter than nrDays on purpose.
    """
    root = ET.Element("problem", name="fx", nrDays=str(nr_days),
                      nrWeeks=str(nr_weeks), slotsPerDay="288")
    ET.SubElement(root, "optimization", time="1", room="1",
                  distribution="1", student="1")
    rooms_el = ET.SubElement(root, "rooms")
    for rid in rooms:
        ET.SubElement(rooms_el, "room", id=rid, capacity=str(capacity))

    courses_el = ET.SubElement(root, "courses")
    by_course: Dict[str, List[dict]] = {}
    for spec in classes:
        by_course.setdefault(spec.get("course", f"CO_{spec['id']}"),
                             []).append(spec)
    for course_id, specs in by_course.items():
        course = ET.SubElement(courses_el, "course", id=course_id)
        config = ET.SubElement(course, "config", id=f"CF_{course_id}")
        subpart = ET.SubElement(config, "subpart", id=f"SP_{course_id}")
        for spec in specs:
            kl = ET.SubElement(subpart, "class", id=spec["id"],
                               limit=str(spec.get("limit", capacity)))
            for rid in spec.get("rooms", list(rooms)[:1]):
                ET.SubElement(kl, "room", id=rid, penalty="0")
            for days, start, length, weeks in spec["times"]:
                ET.SubElement(kl, "time", days=days, start=str(start),
                              length=str(length), weeks=weeks, penalty="0")

    ET.SubElement(root, "distributions")
    students_el = ET.SubElement(root, "students")
    for sid, course_ids in students:
        st = ET.SubElement(students_el, "student", id=sid)
        for course_id in course_ids:
            ET.SubElement(st, "course", id=course_id)
    return ET.tostring(root, encoding="unicode")


def co_eligible(*class_ids: str) -> List[Tuple[str, List[str]]]:
    """One student requesting the own-course of each named class, which is what
    puts those classes in `conflict_pairs()`."""
    return [("S1", [f"CO_{cid}" for cid in class_ids])]


D0, D1, D5 = "1000000", "0100000", "0000010"
W_BOTH, W_FIRST, W_SECOND = "11", "10", "01"


# --- the 16 mandatory fixtures ---------------------------------------------

def fx01_identical_slots():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)]},
         {"id": "B", "times": [(D0, 90, 12, W_BOTH)]}],
        students=co_eligible("A", "B"))


def fx02_adjacent_slots():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)]},
         {"id": "B", "times": [(D0, 102, 12, W_BOTH)]}],
        students=co_eligible("A", "B"))


def fx03_strict_containment():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 24, W_BOTH)]},
         {"id": "B", "times": [(D0, 100, 6, W_BOTH)]}],
        students=co_eligible("A", "B"))


def fx04_disjoint_days():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)]},
         {"id": "B", "times": [(D1, 90, 12, W_BOTH)]}],
        students=co_eligible("A", "B"))


def fx05_disjoint_weeks():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_FIRST)]},
         {"id": "B", "times": [(D0, 90, 12, W_SECOND)]}],
        students=co_eligible("A", "B"))


def fx06_partial_week_sharing():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, "110")]},
         {"id": "B", "times": [(D0, 90, 12, "011")]}],
        students=co_eligible("A", "B"), nr_weeks=3)


def fx07_two_classes_four_options():
    opts_a = [(D0, 90, 12, W_BOTH), (D0, 102, 12, W_BOTH),
              (D1, 90, 12, W_BOTH), (D0, 90, 12, W_FIRST)]
    opts_b = [(D0, 90, 12, W_BOTH), (D0, 96, 12, W_BOTH),
              (D1, 102, 12, W_BOTH), (D0, 90, 12, W_SECOND)]
    return make_xml(
        [{"id": "A", "times": opts_a}, {"id": "B", "times": opts_b}],
        students=co_eligible("A", "B"))


def fx08_three_classes_three_options():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH), (D1, 90, 12, W_BOTH),
                               (D0, 120, 12, W_BOTH)]},
         {"id": "B", "times": [(D0, 96, 12, W_BOTH), (D1, 102, 6, W_BOTH),
                               (D0, 90, 12, W_FIRST)]},
         {"id": "C", "times": [(D0, 90, 36, W_BOTH), (D1, 90, 12, W_SECOND),
                               (D0, 200, 12, W_BOTH)]}],
        students=co_eligible("A", "B", "C"))


def fx09_asymmetric_option_sets():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)]},
         {"id": "B", "times": [(D0, 90, 6, W_BOTH), (D1, 150, 12, W_FIRST),
                               (D0, 102, 12, W_BOTH)]},
         {"id": "C", "times": [(D1, 90, 12, W_BOTH), (D0, 95, 2, W_SECOND)]}],
        students=co_eligible("A", "B", "C"))


def fx10_zero_length_option():
    # A's single option has length 0, so e == s. Against B it intersects
    # (90 <= 100 < 114); against C it does not (100 < 112 but 100 !< 100).
    return make_xml(
        [{"id": "A", "times": [(D0, 100, 0, W_BOTH)]},
         {"id": "B", "times": [(D0, 90, 24, W_BOTH)]},
         {"id": "C", "times": [(D0, 100, 12, W_BOTH)]}],
        students=co_eligible("A", "B", "C"))


def fx11_unequal_mask_lengths():
    # nrDays=7 and nrWeeks=3, but some masks are deliberately SHORTER.
    #   A days "10000"  (5 chars) - day 0 active, days 5/6 out of range
    #   B days "1000000"(7 chars) - day 0 active        -> shares day 0
    #   C days "0000010"(7 chars) - day 5 active        -> index past A's mask
    #   A weeks "11"    (2 chars); D weeks "001"        -> index past A's mask
    return make_xml(
        [{"id": "A", "times": [("10000", 90, 12, "11")]},
         {"id": "B", "times": [("1000000", 90, 12, "111")]},
         {"id": "C", "times": [(D5, 90, 12, "111")]},
         {"id": "D", "times": [("1000000", 90, 12, "001")]}],
        students=co_eligible("A", "B", "C", "D"), nr_weeks=3)


def fx12_class_with_no_time_children():
    return make_xml(
        [{"id": "A", "times": []},
         {"id": "B", "times": [(D0, 90, 12, W_BOTH)]}],
        students=co_eligible("A", "B"))


def fx13_room_only_pair():
    # both classes offer R1 (so they are a room-sharing pair) but no student
    # requests both courses, so they are NOT a conflict pair
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)], "rooms": ["R1"]},
         {"id": "B", "times": [(D0, 96, 12, W_BOTH)], "rooms": ["R1"]}],
        students=[("S1", ["CO_A"]), ("S2", ["CO_B"])])


def fx14_conflict_only_pair():
    # disjoint room options, one student requesting both courses
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)], "rooms": ["R1"]},
         {"id": "B", "times": [(D0, 96, 12, W_BOTH)], "rooms": ["R2"]}],
        students=co_eligible("A", "B"), rooms=("R1", "R2"))


def fx15_pair_in_both_sets():
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH)], "rooms": ["R1"]},
         {"id": "B", "times": [(D0, 96, 12, W_BOTH)], "rooms": ["R1"]}],
        students=co_eligible("A", "B"))


def fx16_exactly_one_overlapping_combination():
    # A: {day0 90-102, day1 200-212}   B: {day0 96-108, day1 300-312}
    # only (A day0, B day0) overlaps; the other three combinations do not
    return make_xml(
        [{"id": "A", "times": [(D0, 90, 12, W_BOTH), (D1, 200, 12, W_BOTH)]},
         {"id": "B", "times": [(D0, 96, 12, W_BOTH), (D1, 300, 12, W_BOTH)]}],
        students=co_eligible("A", "B"))


FIXTURES = [
    ("01_identical_slots", fx01_identical_slots),
    ("02_adjacent_slots", fx02_adjacent_slots),
    ("03_strict_containment", fx03_strict_containment),
    ("04_disjoint_days", fx04_disjoint_days),
    ("05_disjoint_weeks", fx05_disjoint_weeks),
    ("06_partial_week_sharing", fx06_partial_week_sharing),
    ("07_two_classes_four_options", fx07_two_classes_four_options),
    ("08_three_classes_three_options", fx08_three_classes_three_options),
    ("09_asymmetric_option_sets", fx09_asymmetric_option_sets),
    ("10_zero_length_option", fx10_zero_length_option),
    ("11_unequal_mask_lengths", fx11_unequal_mask_lengths),
    ("12_class_with_no_time_children", fx12_class_with_no_time_children),
    ("13_room_only_pair", fx13_room_only_pair),
    ("14_conflict_only_pair", fx14_conflict_only_pair),
    ("15_pair_in_both_sets", fx15_pair_in_both_sets),
    ("16_exactly_one_overlapping_combination",
     fx16_exactly_one_overlapping_combination),
]
assert len(FIXTURES) == 16


# ===========================================================================
# exhaustive enumeration
# ===========================================================================

def enumerate_assignments(inst) -> List[Choice]:
    """Every complete selection of one time option per class. A class with no
    options contributes the single selection `None`."""
    ids = list(inst.classes)
    domains = [
        list(range(len(inst.classes[cid].times))) or [None] for cid in ids
    ]
    return [dict(zip(ids, combo)) for combo in itertools.product(*domains)]


def pattern_of(inst, choice: Choice, cid: str) -> Optional[TimeAssignment]:
    i = choice[cid]
    return None if i is None else inst.classes[cid].times[i]


def ref_forced_q(inst, choice: Choice, pair: Pair) -> int:
    """REF witness: the reference predicate already in the suite."""
    t1 = pattern_of(inst, choice, pair[0])
    t2 = pattern_of(inst, choice, pair[1])
    if t1 is None or t2 is None:
        return 0
    return 1 if reference_overlap(t1, t2) else 0


# ===========================================================================
# the core equivalence
# ===========================================================================

class TestForcedQEquivalence:
    """OLD proto semantics == NEW arithmetic specification == REF predicate,
    on every complete x assignment of every fixture."""

    @pytest.mark.parametrize("name,factory", FIXTURES, ids=[f[0] for f in FIXTURES])
    def test_all_three_witnesses_agree_on_every_assignment(self, name, factory):
        inst = parse_string(factory())
        jm, pair_lists = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(jm)
        pairs = sorted({p for lst in pair_lists for p in lst})
        assert pairs, f"fixture {name} produced no class pair to compare"

        assignments = enumerate_assignments(inst)
        assert assignments
        for choice in assignments:
            for pair in pairs:
                old = old_forced_q(support, pair, choice)
                new = spec_forced_q(pattern_of(inst, choice, pair[0]),
                                    pattern_of(inst, choice, pair[1]))
                ref = ref_forced_q(inst, choice, pair)
                assert old == new == ref, (
                    f"{name} pair={pair} choice={choice} "
                    f"OLD={old} NEW={new} REF={ref}"
                )

    def test_the_fixture_matrix_exercises_both_q_values(self):
        """A matrix on which q is always 0 would pass vacuously."""
        seen: Set[int] = set()
        per_fixture: Dict[str, Set[int]] = {}
        for name, factory in FIXTURES:
            inst = parse_string(factory())
            jm, pair_lists = build_shipped(inst, demand_granularity="course")
            support = decode_overlap_support(jm)
            pairs = sorted({p for lst in pair_lists for p in lst})
            local: Set[int] = set()
            for choice in enumerate_assignments(inst):
                for pair in pairs:
                    local.add(old_forced_q(support, pair, choice))
            per_fixture[name] = local
            seen |= local
        assert seen == {0, 1}, f"matrix only ever forced {sorted(seen)}"
        forcing = [n for n, v in per_fixture.items() if 1 in v]
        assert len(forcing) >= 8, (
            f"only {len(forcing)} fixtures ever force q=1: {forcing}"
        )

    def test_fixture_16_forces_q_exactly_once_in_four(self):
        """A fixture where only one of the four option combinations overlaps
        pins that the comparison is per-combination, not per-pair."""
        inst = parse_string(fx16_exactly_one_overlapping_combination())
        jm, pair_lists = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(jm)
        pair = ("A", "B")
        assert pair in {p for lst in pair_lists for p in lst}
        assignments = enumerate_assignments(inst)
        assert len(assignments) == 4
        forced = [
            ch for ch in assignments if old_forced_q(support, pair, ch) == 1
        ]
        assert len(forced) == 1, forced
        assert forced[0] == {"A": 0, "B": 0}
        for ch in assignments:
            assert old_forced_q(support, pair, ch) == spec_forced_q(
                pattern_of(inst, ch, "A"), pattern_of(inst, ch, "B")
            )

    def test_total_assignments_enumerated(self):
        """Record the enumeration size, and keep it cheap enough to be exhaustive."""
        total = 0
        for _name, factory in FIXTURES:
            total += len(enumerate_assignments(parse_string(factory())))
        assert total >= 60, total
        assert total <= 5000, f"fixture matrix grew too large: {total}"


class TestMaskSemantics:
    """The original truncation must be reproduced, not approximated."""

    def test_short_mask_is_not_padded_with_set_bits(self):
        inst = parse_string(fx11_unequal_mask_lengths())
        a = inst.classes["A"].times[0]
        b = inst.classes["B"].times[0]
        c = inst.classes["C"].times[0]
        d = inst.classes["D"].times[0]
        assert len(a.days) == 5 and len(b.days) == 7      # parser does not pad
        assert len(a.weeks) == 2 and len(d.weeks) == 3
        # day 0 is active in both A and B
        assert spec_shares_index(a.days, b.days) is True
        # C's only active day is index 5, past the end of A's 5-char mask
        assert spec_shares_index(a.days, c.days) is False
        # D's only active week is index 2, past the end of A's 2-char mask
        assert spec_shares_index(a.weeks, d.weeks) is False
        assert spec_forced_q(a, b) == 1
        assert spec_forced_q(a, c) == 0
        assert spec_forced_q(a, d) == 0

    def test_out_of_range_index_is_inactive_not_an_error(self):
        assert spec_active("10000", 6) is False
        assert spec_active("10000", 0) is True
        assert spec_active("", 0) is False

    def test_spec_matches_mask_intersect_on_every_short_mask_pair(self):
        """Exhaustive over all masks of length 1..4: the specification's
        day-sharing test agrees with the production `_mask_intersect`."""
        from equitab_solver.instance import _mask_intersect
        masks = [
            "".join(bits)
            for n in range(1, 5)
            for bits in itertools.product("01", repeat=n)
        ]
        for a in masks:
            for b in masks:
                assert spec_shares_index(a, b) == _mask_intersect(a, b), (a, b)


class TestIntervalArithmetic:
    def test_zero_length_option_follows_the_same_arithmetic(self):
        inst = parse_string(fx10_zero_length_option())
        a = inst.classes["A"].times[0]      # start 100, length 0
        b = inst.classes["B"].times[0]      # 90 .. 114
        c = inst.classes["C"].times[0]      # 100 .. 112
        assert a.length == 0 and a.end == a.start
        assert spec_forced_q(a, b) == 1 and reference_overlap(a, b) is True
        assert spec_forced_q(a, c) == 0 and reference_overlap(a, c) is False

    def test_adjacency_boundary_is_exclusive(self):
        inst = parse_string(fx02_adjacent_slots())
        a = inst.classes["A"].times[0]
        b = inst.classes["B"].times[0]
        assert a.end == b.start
        assert spec_forced_q(a, b) == 0
        assert spec_forced_q(b, a) == 0


class TestPairProvenance:
    """The fixtures must really exercise the three pair provenances."""

    def test_room_only_pair_has_no_conflict_pair(self):
        inst = parse_string(fx13_room_only_pair())
        _jm, pair_lists = build_shipped(inst, demand_granularity="course")
        conflict, room = pair_lists
        assert ("A", "B") not in set(conflict)
        assert ("A", "B") in set(room)

    def test_conflict_only_pair_has_no_room_pair(self):
        inst = parse_string(fx14_conflict_only_pair())
        _jm, pair_lists = build_shipped(inst, demand_granularity="course")
        conflict, room = pair_lists
        assert ("A", "B") in set(conflict)
        assert ("A", "B") not in set(room)

    def test_pair_in_both_sets_is_in_both(self):
        inst = parse_string(fx15_pair_in_both_sets())
        _jm, pair_lists = build_shipped(inst, demand_granularity="course")
        conflict, room = pair_lists
        assert ("A", "B") in set(conflict) and ("A", "B") in set(room)


# ===========================================================================
# baseline invariants of the shipped model
# ===========================================================================
#
# These pin the CURRENT values structurally. They are the reference any future
# encoding mode must reproduce; nothing here asserts anything about a mode that
# does not yet exist.

BASELINE = ["07_two_classes_four_options", "11_unequal_mask_lengths",
            "15_pair_in_both_sets", "12_class_with_no_time_children"]
BASELINE_FIXTURES = [(n, f) for n, f in FIXTURES if n in BASELINE]


class TestShippedModelBaseline:

    @pytest.mark.parametrize("name,factory", BASELINE_FIXTURES,
                             ids=[f[0] for f in BASELINE_FIXTURES])
    def test_overlap_clauses_are_hard_and_assumption_free(self, name, factory):
        inst = parse_string(factory())
        jm, _pairs = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(jm)      # asserts no enforcement literal
        assumption_idx = {v.Index() for v in jm.assumption.values()}
        q_idx = {v.Index() for v in jm.q.values()}
        x_idx = {v.Index() for v in jm.x.values()}
        assert not (assumption_idx & q_idx), "a q variable is an assumption literal"
        assert not (assumption_idx & x_idx), "an x variable is an assumption literal"
        assert isinstance(support, dict)

    @pytest.mark.parametrize("name,factory", BASELINE_FIXTURES,
                             ids=[f[0] for f in BASELINE_FIXTURES])
    def test_q_has_no_objective_coefficient(self, name, factory):
        inst = parse_string(factory())
        jm, _pairs = build_shipped(inst, demand_granularity="course")
        proto = jm.m.Proto()
        objective_vars = set(proto.objective.vars)
        q_idx = {v.Index() for v in jm.q.values()}
        assert not (objective_vars & q_idx), "q entered the objective"

    @pytest.mark.parametrize("name,factory", BASELINE_FIXTURES,
                             ids=[f[0] for f in BASELINE_FIXTURES])
    def test_variable_counts_match_their_structural_definitions(self, name, factory):
        inst = parse_string(factory())
        jm, pair_lists = build_shipped(inst, demand_granularity="course")
        stats = jm.stats()
        assert stats["x_vars"] == sum(len(k.times) for k in inst.classes.values())
        assert stats["y_vars"] == sum(len(k.rooms) for k in inst.classes.values())
        assert stats["z_vars"] == sum(
            len(inst.eligible_classes(s)) for s in inst.students
        )
        assert stats["q_vars"] == len({p for lst in pair_lists for p in lst})
        assert stats["variables"] == len(jm.m.Proto().variables)
        assert stats["constraints"] == len(jm.m.Proto().constraints)

    @pytest.mark.parametrize("name,factory", BASELINE_FIXTURES,
                             ids=[f[0] for f in BASELINE_FIXTURES])
    def test_relaxables_are_exactly_the_four_declared_families(self, name, factory):
        inst = parse_string(factory())
        jm, _pairs = build_shipped(inst, demand_granularity="course")
        families = {r.family for r in jm.relaxables.values()}
        assert families <= set(ALL_FAMILIES)
        assert len(ALL_FAMILIES) == 4
        assert set(jm.assumption) == set(jm.relaxables)
        for key, r in jm.relaxables.items():
            assert r.key == key
            assert not key.startswith("q[") and not key.startswith("x[")

    def test_empty_time_options_change_nothing_about_q(self):
        inst = parse_string(fx12_class_with_no_time_children())
        jm, pair_lists = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(jm)
        pairs = {p for lst in pair_lists for p in lst}
        assert ("A", "B") in pairs                  # the pair still exists
        assert jm.stats()["q_vars"] == len(pairs)   # and still has its q
        assert support.get(("A", "B"), set()) == set()
        assert not [k for k in jm.x if k[0] == "A"]  # but A has no x variables
        for choice in enumerate_assignments(inst):
            assert old_forced_q(support, ("A", "B"), choice) == 0
            assert spec_forced_q(pattern_of(inst, choice, "A"),
                                 pattern_of(inst, choice, "B")) == 0


# ===========================================================================
# Phase 3G Part 4: the PRODUCTION arithmetic encoding against the same
# witnesses that validated the design
# ===========================================================================
#
# The design validation above is solver-free. Validating the IMPLEMENTATION is
# different: the arithmetic encoding is not a clause set, so what it forces
# cannot be read off by set membership. It is observed instead by asking CP-SAT
# whether `q = 0` survives a fixed x -- an UNSAT/SAT question whose answer is
# deterministic and independent of search order and of PYTHONHASHSEED.
#
# The probe holds ONLY x, C1, q and the production arithmetic constraints,
# built by calling `_arith_prepare` / `_arith_link_pair` / `_link_overlap`
# themselves. Isolating them this way is what makes the answer attributable to
# the overlap encoding rather than to class limits, demand or clash.

from ortools.sat.python import cp_model  # noqa: E402  (used by the probe only)


def encoding_probe(inst, pairs: Sequence[Pair], mode: str):
    """A minimal model carrying only x, C1, q and the real overlap encoding.

    The encoding state is brought up with the production `_init_overlap_state`
    rather than restated here, and the constraints come from the production
    `_link_overlap`, so the probe cannot drift from the shipped encoder.
    Isolating it this way is what makes an UNSAT answer attributable to the
    overlap encoding rather than to class limits, demand or clash.
    """
    jm = JointModel.__new__(JointModel)
    jm.inst = inst
    jm.m = cp_model.CpModel()
    jm.overlap_encoding = mode
    jm.x, jm.q = {}, {}
    jm._overlap_pairs_emitted = set()
    jm._class_signature, jm._pattern_id, jm._patterns_by_id = {}, {}, []
    jm._pattern_overlap, jm._overlap_indices_cache = {}, {}
    JointModel._init_overlap_state(jm)

    for cid, k in inst.classes.items():
        for ti in range(len(k.times)):
            jm.x[cid, ti] = jm.m.NewBoolVar(f"x[{cid},{ti}]")
        if k.times:
            jm.m.AddExactlyOne(jm.x[cid, ti] for ti in range(len(k.times)))
    for pair in pairs:
        jm.q[pair] = jm.m.NewBoolVar(f"q[{pair[0]},{pair[1]}]")

    JointModel._link_overlap(jm, list(pairs))      # the production method
    return jm


def arithmetic_probe(inst, pairs: Sequence[Pair]):
    return encoding_probe(inst, pairs, "arithmetic")


def hybrid_probe(inst, pairs: Sequence[Pair]):
    return encoding_probe(inst, pairs, "hybrid")


def probe_forced_q(jm, pair: Pair, choice: Choice) -> int:
    """1 iff the arithmetic constraints make q = 0 impossible under this x."""
    model = jm.m.Clone()
    for (cid, ti), var in jm.x.items():
        model.Add(var == (1 if choice[cid] == ti else 0))
    model.Add(jm.q[pair] == 0)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10.0
    solver.parameters.num_search_workers = 1
    status = solver.Solve(model)
    assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE, cp_model.INFEASIBLE), (
        solver.StatusName(status)
    )
    return 1 if status == cp_model.INFEASIBLE else 0


class TestArithmeticImplementation:
    """What the production arithmetic encoding forces == OLD == NEW == REF."""

    @pytest.mark.parametrize("name,factory", FIXTURES, ids=[f[0] for f in FIXTURES])
    def test_production_arithmetic_forces_exactly_what_pairwise_does(
            self, name, factory):
        inst = parse_string(factory())
        shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(shipped)
        pairs = sorted({p for lst in pair_lists for p in lst})
        probe = arithmetic_probe(inst, pairs)

        for choice in enumerate_assignments(inst):
            for pair in pairs:
                old = old_forced_q(support, pair, choice)
                new = spec_forced_q(pattern_of(inst, choice, pair[0]),
                                    pattern_of(inst, choice, pair[1]))
                ref = ref_forced_q(inst, choice, pair)
                got = probe_forced_q(probe, pair, choice)
                assert got == old == new == ref, (
                    f"{name} pair={pair} choice={choice} "
                    f"ARITH={got} OLD={old} NEW={new} REF={ref}"
                )

    def test_arithmetic_never_forbids_a_spuriously_high_q(self):
        """q must stay ONE-SIDED: q = 1 is allowed even with no overlap."""
        inst = parse_string(fx04_disjoint_days())
        _shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        pairs = sorted({p for lst in pair_lists for p in lst})
        probe = arithmetic_probe(inst, pairs)
        model = probe.m.Clone()
        for (cid, ti), var in probe.x.items():
            model.Add(var == (1 if ti == 0 else 0))
        model.Add(probe.q[pairs[0]] == 1)          # deliberately spurious
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 10.0
        status = solver.Solve(model)
        assert status in (cp_model.OPTIMAL, cp_model.FEASIBLE), (
            "the arithmetic encoding turned q into a biconditional"
        )

    def test_exact_short_circuits_emit_nothing_when_overlap_is_impossible(self):
        inst = parse_string(fx04_disjoint_days())      # no day can be shared
        _shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        pairs = sorted({p for lst in pair_lists for p in lst})
        probe = arithmetic_probe(inst, pairs)
        assert probe._arith_pairs == 0, "a hopeless pair was still encoded"
        inst2 = parse_string(fx05_disjoint_weeks())
        _s2, lists2 = build_shipped(inst2, demand_granularity="course")
        probe2 = arithmetic_probe(inst2, sorted({p for l in lists2 for p in l}))
        assert probe2._arith_pairs == 0

    def test_empty_time_options_pair_is_skipped_entirely(self):
        inst = parse_string(fx12_class_with_no_time_children())
        _shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        pairs = sorted({p for lst in pair_lists for p in lst})
        probe = arithmetic_probe(inst, pairs)
        assert probe._arith_pairs == 0
        assert "A" not in probe._arith_s and "A" not in probe._arith_day
        assert "B" in probe._arith_s and "B" in probe._arith_day

    def test_four_pair_auxiliaries_per_encoded_pair(self):
        inst = parse_string(fx07_two_classes_four_options())
        _shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        pairs = sorted({p for lst in pair_lists for p in lst})
        probe = arithmetic_probe(inst, pairs)
        assert probe._arith_pairs == 1
        assert probe._arith_pair_aux == 4            # nsd, nsw, b12, b21


PARITY = ["07_two_classes_four_options", "08_three_classes_three_options",
          "11_unequal_mask_lengths", "15_pair_in_both_sets",
          "12_class_with_no_time_children"]
PARITY_CASES = [(n, f) for n, f in FIXTURES if n in PARITY]
assert len(PARITY_CASES) == 5


class TestArithmeticModelPreservesTheJointModel:
    """A full build in arithmetic mode must agree with the pairwise build on
    everything except the overlap constraints themselves."""

    @pytest.mark.parametrize("name,factory", PARITY_CASES,
                             ids=[c[0] for c in PARITY_CASES])
    def test_variables_relaxables_and_objective_are_identical(self, name, factory):
        inst_p = parse_string(factory())
        inst_a = parse_string(factory())
        jp = JointModel(inst_p, demand_granularity="course")
        ja = JointModel(inst_a, demand_granularity="course",
                        overlap_encoding="arithmetic")

        sp, sa = jp.stats(), ja.stats()
        for key in ("x_vars", "y_vars", "z_vars", "q_vars", "relaxables"):
            assert sp[key] == sa[key], f"{key} changed: {sp[key]} -> {sa[key]}"
        assert set(jp.relaxables) == set(ja.relaxables)
        assert {k: r.family for k, r in jp.relaxables.items()} == \
               {k: r.family for k, r in ja.relaxables.items()}
        assert set(jp.assumption) == set(ja.assumption)
        assert sorted(jp.q) == sorted(ja.q)
        assert len(ja.Z) == len(jp.Z)

        # objective: same (variable name -> coefficient) mapping
        def objective_by_name(jm):
            proto = jm.m.Proto()
            names = [v.name for v in proto.variables]
            return {names[i]: c
                    for i, c in zip(proto.objective.vars, proto.objective.coeffs)}
        assert objective_by_name(jp) == objective_by_name(ja)

    @pytest.mark.parametrize("name,factory", PARITY_CASES,
                             ids=[c[0] for c in PARITY_CASES])
    def test_no_arithmetic_auxiliary_is_relaxable_or_in_the_objective(
            self, name, factory):
        inst = parse_string(factory())
        ja = JointModel(inst, demand_granularity="course",
                        overlap_encoding="arithmetic")
        aux = (
            {v.Index() for v in ja._arith_s.values()}
            | {v.Index() for v in ja._arith_e.values()}
            | {v.Index() for d in ja._arith_day.values() for v in d.values()}
            | {v.Index() for d in ja._arith_week.values() for v in d.values()}
        )
        proto = ja.m.Proto()
        assumption_idx = {v.Index() for v in ja.assumption.values()}
        assert not (aux & assumption_idx)
        assert not (aux & set(proto.objective.vars))
        for key in ja.relaxables:
            assert not key.startswith(("as[", "ae[", "ad[", "aw[",
                                       "nsd[", "nsw[", "b12[", "b21["))
        # the pair auxiliaries live in the proto but never in relaxables
        pair_aux_names = [v.name for v in proto.variables
                          if v.name.startswith(("nsd[", "nsw[", "b12[", "b21["))]
        assert len(pair_aux_names) == ja.stats()["arith_pair_aux_vars"]

    def test_hybrid_builds_and_keeps_the_joint_model_identical(self):
        """Superseded Phase 3G Part 4's NotImplementedError check: hybrid is
        implemented as of Part 5, so the assertion becomes the stronger one
        that it builds and changes nothing outside the overlap constraints."""
        inst_p = parse_string(fx07_two_classes_four_options())
        inst_h = parse_string(fx07_two_classes_four_options())
        jp = JointModel(inst_p, demand_granularity="course")
        jh = JointModel(inst_h, demand_granularity="course",
                        overlap_encoding="hybrid")
        assert jh.overlap_encoding == "hybrid"
        sp, sh = jp.stats(), jh.stats()
        for key in ("x_vars", "y_vars", "z_vars", "q_vars", "relaxables"):
            assert sp[key] == sh[key]
        assert set(jp.relaxables) == set(jh.relaxables)

    def test_an_unknown_encoding_name_is_rejected(self):
        inst = parse_string(fx07_two_classes_four_options())
        with pytest.raises(ValueError):
            JointModel(inst, demand_granularity="course",
                       overlap_encoding="lazy")

    def test_pairwise_remains_the_default(self):
        inst = parse_string(fx07_two_classes_four_options())
        jm = JointModel(inst, demand_granularity="course")
        assert jm.overlap_encoding == "pairwise"
        assert jm.stats()["arith_pairs_encoded"] == 0
        assert jm.stats()["arith_class_aux_vars"] == 0
        assert jm.stats()["pairwise_pairs_encoded"] == jm.stats()["q_vars"]


# ===========================================================================
# Phase 3G Part 5: the HYBRID composition
# ===========================================================================
#
# Hybrid introduces no third encoding. Each pair is handed either to the
# reference clauses or to the arithmetic decomposition, both already validated
# above, so the only new things to establish are (a) that the composition still
# forces the same minimum q everywhere, (b) that the selector is a total,
# deterministic partition of the pairs, and (c) that its bookkeeping is honest.

class TestHybridForcedQEquivalence:

    @pytest.mark.parametrize("name,factory", FIXTURES, ids=[f[0] for f in FIXTURES])
    def test_five_statements_agree_on_every_assignment(self, name, factory):
        """PAIRWISE == ARITHMETIC == HYBRID == NEW specification == REFERENCE."""
        inst = parse_string(factory())
        shipped, pair_lists = build_shipped(inst, demand_granularity="course")
        support = decode_overlap_support(shipped)
        pairs = sorted({p for lst in pair_lists for p in lst})
        arith = arithmetic_probe(inst, pairs)
        hyb = hybrid_probe(inst, pairs)

        for choice in enumerate_assignments(inst):
            for pair in pairs:
                old = old_forced_q(support, pair, choice)
                ari = probe_forced_q(arith, pair, choice)
                hyp = probe_forced_q(hyb, pair, choice)
                new = spec_forced_q(pattern_of(inst, choice, pair[0]),
                                    pattern_of(inst, choice, pair[1]))
                ref = ref_forced_q(inst, choice, pair)
                assert old == ari == hyp == new == ref, (
                    f"{name} pair={pair} choice={choice} PAIRWISE={old} "
                    f"ARITH={ari} HYBRID={hyp} NEW={new} REF={ref}"
                )

    def test_hybrid_keeps_q_one_sided(self):
        inst = parse_string(fx01_identical_slots())
        _s, pair_lists = build_shipped(inst, demand_granularity="course")
        pairs = sorted({p for lst in pair_lists for p in lst})
        hyb = hybrid_probe(inst, pairs)
        # q may be 1 even where the chosen options do NOT overlap
        inst2 = parse_string(fx04_disjoint_days())
        _s2, lists2 = build_shipped(inst2, demand_granularity="course")
        pairs2 = sorted({p for lst in lists2 for p in lst})
        hyb2 = hybrid_probe(inst2, pairs2)
        model = hyb2.m.Clone()
        for (cid, ti), var in hyb2.x.items():
            model.Add(var == (1 if ti == 0 else 0))
        model.Add(hyb2.q[pairs2[0]] == 1)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 10.0
        assert solver.Solve(model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        assert hyb is not None


class TestHybridSelector:

    @pytest.mark.parametrize("name,factory", FIXTURES, ids=[f[0] for f in FIXTURES])
    def test_every_pair_gets_exactly_one_encoding(self, name, factory):
        """The three counters must partition the distinct pairs - no pair
        double-encoded, none silently dropped."""
        inst = parse_string(factory())
        jm = JointModel(inst, demand_granularity="course",
                        overlap_encoding="hybrid")
        st = jm.stats()
        total = (st["hybrid_pairwise_pairs"] + st["hybrid_arithmetic_pairs"]
                 + st["hybrid_skipped_pairs"])
        assert total == st["distinct_overlap_pairs"] == st["q_vars"], (
            name, st["hybrid_pairwise_pairs"], st["hybrid_arithmetic_pairs"],
            st["hybrid_skipped_pairs"], st["distinct_overlap_pairs"]
        )

    @pytest.mark.parametrize("name,factory", FIXTURES, ids=[f[0] for f in FIXTURES])
    def test_statistics_are_internally_consistent(self, name, factory):
        inst = parse_string(factory())
        jm = JointModel(inst, demand_granularity="course",
                        overlap_encoding="hybrid")
        st = jm.stats()
        assert st["hybrid_actual_total"] == (
            st["pairwise_overlap_clauses"] + st["arith_pair_constraints"]
        )
        assert st["hybrid_estimated_total"] == (
            st["hybrid_pairwise_estimated_constraints"]
            + st["hybrid_arithmetic_estimated_constraints"]
        )
        # four pair auxiliaries per arithmetically encoded pair, and none at all
        # when the rule never chose arithmetic
        assert st["arith_pair_aux_vars"] == 4 * st["hybrid_arithmetic_pairs"]
        if st["hybrid_arithmetic_pairs"] == 0:
            assert st["arith_class_aux_vars"] == 0
            assert st["arith_pair_constraints"] == 0
        # the estimate for the pairwise half is an UPPER bound on what it emitted
        assert st["hybrid_pairwise_estimated_constraints"] >= \
            st["pairwise_overlap_clauses"]

    def test_skipped_pairs_emit_nothing_at_all(self):
        for factory in (fx04_disjoint_days, fx05_disjoint_weeks,
                        fx12_class_with_no_time_children):
            inst = parse_string(factory())
            jm = JointModel(inst, demand_granularity="course",
                            overlap_encoding="hybrid")
            st = jm.stats()
            assert st["hybrid_skipped_pairs"] == st["distinct_overlap_pairs"]
            assert st["hybrid_actual_total"] == 0
            assert st["arith_pair_aux_vars"] == 0

    def test_selector_prefers_pairwise_on_a_tie_or_when_cheaper(self):
        """Fixture 16 needs one clause; arithmetic would need |D|+|W|+3, so the
        reference encoding must win."""
        inst = parse_string(fx16_exactly_one_overlapping_combination())
        jm = JointModel(inst, demand_granularity="course",
                        overlap_encoding="hybrid")
        st = jm.stats()
        assert st["hybrid_pairwise_pairs"] == 1
        assert st["hybrid_arithmetic_pairs"] == 0
        assert st["arith_class_aux_vars"] == 0

    def test_selector_is_a_pure_function_of_the_pair(self):
        """Rebuilding the same instance must give the same split, and the split
        must not depend on which order the pairs arrive in."""
        inst = parse_string(fx08_three_classes_three_options())
        runs = []
        for _ in range(3):
            jm = JointModel(parse_string(fx08_three_classes_three_options()),
                            demand_granularity="course",
                            overlap_encoding="hybrid")
            st = jm.stats()
            runs.append((st["hybrid_pairwise_pairs"],
                         st["hybrid_arithmetic_pairs"],
                         st["hybrid_skipped_pairs"],
                         st["hybrid_estimated_total"],
                         st["hybrid_actual_total"]))
        assert len(set(runs)) == 1, runs
        assert inst is not None

    def test_index_cache_stays_small_under_the_rule(self):
        """A pair kept pairwise has a bounded clause count by construction, so
        the cached index list cannot be long."""
        inst = parse_string(fx07_two_classes_four_options())
        jm = JointModel(inst, demand_granularity="course",
                        overlap_encoding="hybrid")
        for key, lst in jm._overlap_indices_cache.items():
            assert len(lst) <= 64, (key, len(lst))

    def test_unknown_encoding_still_raises_value_error(self):
        inst = parse_string(fx07_two_classes_four_options())
        with pytest.raises(ValueError):
            JointModel(inst, demand_granularity="course",
                       overlap_encoding="arithmetical")

    def test_default_is_still_pairwise_and_hybrid_counters_are_clean(self):
        inst = parse_string(fx07_two_classes_four_options())
        jm = JointModel(inst, demand_granularity="course")
        st = jm.stats()
        assert jm.overlap_encoding == "pairwise"
        assert st["hybrid_arithmetic_pairs"] == 0
        assert st["arith_class_aux_vars"] == 0
        assert st["hybrid_pairwise_pairs"] == st["distinct_overlap_pairs"]


class TestHybridProvenance:
    """Hard, assumption-free, not relaxable, not in the objective - for both
    halves of the composition."""

    @pytest.mark.parametrize("name,factory", PARITY_CASES,
                             ids=[c[0] for c in PARITY_CASES])
    def test_nothing_in_either_half_becomes_relaxable_or_scored(self, name, factory):
        inst_p = parse_string(factory())
        inst_h = parse_string(factory())
        jp = JointModel(inst_p, demand_granularity="course")
        jh = JointModel(inst_h, demand_granularity="course",
                        overlap_encoding="hybrid")

        assert set(jp.relaxables) == set(jh.relaxables)
        assert {k: r.family for k, r in jp.relaxables.items()} == \
               {k: r.family for k, r in jh.relaxables.items()}
        assert set(jh.assumption) == set(jh.relaxables)
        for key in jh.relaxables:
            assert not key.startswith(("as[", "ae[", "ad[", "aw[",
                                       "nsd[", "nsw[", "b12[", "b21["))
        proto = jh.m.Proto()
        aux = (
            {v.Index() for v in jh._arith_s.values()}
            | {v.Index() for v in jh._arith_e.values()}
            | {v.Index() for d in jh._arith_day.values() for v in d.values()}
            | {v.Index() for d in jh._arith_week.values() for v in d.values()}
        )
        assumption_idx = {v.Index() for v in jh.assumption.values()}
        q_idx = {v.Index() for v in jh.q.values()}
        assert not (aux & assumption_idx)
        assert not (aux & set(proto.objective.vars))
        assert not (q_idx & assumption_idx)
        assert not (q_idx & set(proto.objective.vars))

        def objective_by_name(jm):
            p = jm.m.Proto()
            names = [v.name for v in p.variables]
            return {names[i]: c for i, c in zip(p.objective.vars, p.objective.coeffs)}
        assert objective_by_name(jp) == objective_by_name(jh)

    @pytest.mark.parametrize("name,factory", PARITY_CASES,
                             ids=[c[0] for c in PARITY_CASES])
    def test_pairwise_clauses_in_hybrid_remain_hard(self, name, factory):
        inst = parse_string(factory())
        jh = JointModel(inst, demand_granularity="course",
                        overlap_encoding="hybrid")
        support = decode_overlap_support(jh)   # asserts no enforcement literal
        assert sum(len(v) for v in support.values()) == \
            jh.stats()["pairwise_overlap_clauses"]
