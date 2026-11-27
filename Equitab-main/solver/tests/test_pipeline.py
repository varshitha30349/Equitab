"""
Solver-side tests for the EQUITAB research pipeline.

All fixtures are deterministic synthetic instances. None of these results is a
paper finding; they verify that the implementation does what it claims.

No ITC-2019 instance has been loaded, so nothing here claims ITC-2019 validation.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from equitab_solver import equity, incidence, mcs, solution, strategies
from equitab_solver.generate import GenConfig, generate
from equitab_solver.infeasibility import (
    capacity_tighten,
    demand_broaden,
    find_threshold,
)
from equitab_solver.instance import (
    BOM,
    MalformedInstance,
    assert_prolog_safe,
    parse_string,
    parse_xml,
    validate_parse,
)
from equitab_solver.model import JointModel
from equitab_solver.mus import Diagnoser


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

def _xml(cfg: GenConfig) -> str:
    return ET.tostring(generate(cfg), encoding="unicode")


SMALL = GenConfig(
    name="t_small", n_courses=4, sections_per_course=2, n_students=20,
    courses_per_student=2, n_rooms=3, room_capacity=20, class_limit=20,
    n_periods=5, seed=7,
)


@pytest.fixture(scope="module")
def small_instance():
    return parse_string(_xml(SMALL))


@pytest.fixture(scope="module")
def infeasible_instance(small_instance):
    """A variant tightened just far enough to be infeasible.

    find_threshold searches for the LARGEST beta still infeasible, because an
    instance broken by drastic scaling has many overlapping causes.
    """
    def is_infeasible(inst):
        jm = JointModel(inst, demand_granularity="course")
        status, _, _ = jm.solve(time_limit=20)
        return status == "INFEASIBLE"

    beta, _trace = find_threshold(small_instance, is_infeasible, lo=0.05, hi=1.0, tol=0.05)
    assert not math.isnan(beta), "fixture never became infeasible"
    return capacity_tighten(small_instance, beta).instance, beta


# ---------------------------------------------------------------------------
# A. XML parsing
# ---------------------------------------------------------------------------

class TestParsing:
    def test_round_trip_matches_generator(self, small_instance):
        s = small_instance.summary()
        assert s["students"] == SMALL.n_students
        assert s["courses"] == SMALL.n_courses
        assert s["classes"] == SMALL.n_courses * SMALL.sections_per_course
        assert s["rooms"] == SMALL.n_rooms

    def test_validator_is_clean_on_a_well_formed_instance(self, small_instance):
        assert validate_parse(small_instance) == []

    def test_student_variables_restricted_to_requested_courses(self, small_instance):
        for sid in small_instance.students:
            eligible = small_instance.eligible_classes(sid)
            for cid in eligible:
                assert small_instance.classes[cid].course_id in small_instance.students[sid].course_ids

    def test_conflict_pairs_are_co_eligible_only(self, small_instance):
        pairs = small_instance.conflict_pairs()
        for c1, c2 in pairs:
            shared = any(
                c1 in small_instance.eligible_classes(s)
                and c2 in small_instance.eligible_classes(s)
                for s in small_instance.students
            )
            assert shared

    def test_malformed_xml_is_rejected_not_silently_accepted(self):
        with pytest.raises(MalformedInstance):
            parse_string("<problem><unclosed>")

    def test_wrong_root_element_is_rejected(self):
        with pytest.raises(MalformedInstance):
            parse_string("<notaproblem/>")

    def test_doctype_with_internal_subset_is_refused(self):
        # unchanged assertion; renamed because a plain external DOCTYPE is now
        # accepted and the old name implied every DOCTYPE was refused
        with pytest.raises(MalformedInstance):
            parse_string('<!DOCTYPE x [<!ENTITY a "b">]><problem/>')

    def test_parse_xml_and_parse_string_agree(self, tmp_path, small_instance):
        path = tmp_path / "i.xml"
        path.write_text(_xml(SMALL), encoding="utf-8")
        from_disk = parse_xml(str(path))
        assert from_disk.summary() == small_instance.summary()

    def test_time_overlap_requires_week_day_and_interval(self, small_instance):
        from equitab_solver.instance import TimeAssignment

        a = TimeAssignment(days="10000", start=0, length=10, weeks="1")
        same = TimeAssignment(days="10000", start=5, length=10, weeks="1")
        other_day = TimeAssignment(days="01000", start=5, length=10, weeks="1")
        other_week = TimeAssignment(days="10000", start=5, length=10, weeks="0")
        apart = TimeAssignment(days="10000", start=50, length=10, weeks="1")

        assert a.overlaps(same)
        assert not a.overlaps(other_day)
        assert not a.overlaps(other_week)
        assert not a.overlaps(apart)


# ---------------------------------------------------------------------------
# A2. XML prolog security
#
# The official ITC-2019 files open with a UTF-8 BOM and the competition's
# DOCTYPE:
#
#     \ufeff<?xml version="1.0" encoding="UTF-8"?>
#     <!DOCTYPE problem PUBLIC "-//ITC 2019//DTD Problem Format/EN" "...dtd">
#
# All 36 of them were refused by the previous blanket DOCTYPE check. These
# tests pin the narrower rule that replaced it: the internal subset is what
# enables entity expansion, so that is what stays refused.
#
# Measured against stdlib ElementTree in this codebase, which is why the rule
# is drawn here rather than at the DOCTYPE:
#   external DOCTYPE, no internal subset -> parsed, external DTD NOT fetched
#   internal subset declaring entities   -> EXPANDED (194 bytes of document
#                                           produced a 1000-character value)
# ---------------------------------------------------------------------------

OFFICIAL_DECL = '<?xml version="1.0" encoding="UTF-8"?>'
OFFICIAL_DOCTYPE = (
    '<!DOCTYPE problem PUBLIC "-//ITC 2019//DTD Problem Format/EN" '
    '"http://www.itc2019.org/itc2019.dtd">'
)
MINIMAL_BODY = (
    '<problem name="t" nrDays="5" nrWeeks="1" slotsPerDay="288">'
    "<rooms/><courses/><distributions/><students/></problem>"
)


class TestXmlPrologSecurity:
    # ---- the four required cases ------------------------------------

    def test_official_itc2019_doctype_with_bom_is_accepted(self):
        """1. official ITC-2019 DOCTYPE + BOM -> accepted."""
        text = BOM + OFFICIAL_DECL + "\n" + OFFICIAL_DOCTYPE + "\n" + MINIMAL_BODY
        inst = parse_string(text)
        assert inst.name == "t"
        assert inst.nr_days == 5

    def test_entity_declaration_is_rejected(self):
        """2. <!ENTITY ...> -> rejected."""
        text = OFFICIAL_DECL + '\n<!ENTITY evil "x">\n' + MINIMAL_BODY
        with pytest.raises(MalformedInstance, match="ENTITY declarations"):
            parse_string(text)

    def test_doctype_with_internal_subset_is_rejected(self):
        """3. DOCTYPE with an internal subset -> rejected."""
        text = (
            OFFICIAL_DECL
            + '\n<!DOCTYPE problem [<!ENTITY a "AAA">]>\n'
            + MINIMAL_BODY
        )
        with pytest.raises(MalformedInstance):
            parse_string(text)

    def test_plain_xml_without_doctype_is_accepted(self):
        """4. normal XML without a DOCTYPE -> accepted."""
        assert parse_string(OFFICIAL_DECL + "\n" + MINIMAL_BODY).name == "t"
        assert parse_string(MINIMAL_BODY).name == "t"      # no declaration either

    # ---- the additional cases verified by hand, kept ----------------

    def test_entity_expansion_bomb_is_rejected(self):
        """The vector the rule exists to close. Without the guard this
        expands; the assertion is that it never reaches the parser."""
        bomb = (
            OFFICIAL_DECL
            + '\n<!DOCTYPE problem ['
            + '<!ENTITY a "xxxxxxxxxx">'
            + '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
            + '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
            + ']>\n<problem name="&c;"/>'
        )
        with pytest.raises(MalformedInstance):
            parse_string(bomb)

    def test_empty_internal_subset_is_still_rejected(self):
        """An empty [] declares nothing, but allowing the bracket at all would
        make the rule about entities rather than about structure."""
        text = OFFICIAL_DECL + "\n<!DOCTYPE problem []>\n" + MINIMAL_BODY
        with pytest.raises(MalformedInstance, match="internal subset"):
            parse_string(text)

    def test_lowercase_spelling_does_not_evade_the_guard(self):
        text = (
            OFFICIAL_DECL
            + '\n<!doctype problem [<!entity a "x">]>\n'
            + MINIMAL_BODY
        )
        with pytest.raises(MalformedInstance):
            parse_string(text)

    def test_two_doctype_declarations_are_rejected(self):
        text = (
            OFFICIAL_DECL
            + "\n" + OFFICIAL_DOCTYPE
            + "\n" + OFFICIAL_DOCTYPE
            + "\n" + MINIMAL_BODY
        )
        with pytest.raises(MalformedInstance, match="more than one DOCTYPE"):
            parse_string(text)

    def test_unterminated_doctype_is_rejected(self):
        text = OFFICIAL_DECL + '\n<!DOCTYPE problem PUBLIC "a" "b"\n' + MINIMAL_BODY
        with pytest.raises(MalformedInstance, match="unterminated DOCTYPE"):
            parse_string(text)

    def test_brackets_and_gt_inside_quoted_identifiers_are_not_structure(self):
        """The scanner honours quoted literals, so a '[' or '>' inside a system
        identifier is not mistaken for an internal subset or for the end of the
        declaration."""
        for sysid in ("weird[name].dtd", "a>b.dtd"):
            text = (
                OFFICIAL_DECL
                + f'\n<!DOCTYPE problem SYSTEM "{sysid}">\n'
                + MINIMAL_BODY
            )
            assert parse_string(text).name == "t"

    def test_guard_is_callable_on_its_own_and_returns_none_when_safe(self):
        """experiments/instances.py calls it directly on a file's first bytes,
        so it has to be usable without parsing the whole document."""
        assert assert_prolog_safe(OFFICIAL_DECL + "\n" + OFFICIAL_DOCTYPE) is None
        with pytest.raises(MalformedInstance):
            assert_prolog_safe('<!DOCTYPE problem [<!ENTITY a "b">]>')

    def test_bom_is_stripped_rather_than_reaching_the_parser(self):
        assert parse_string(BOM + MINIMAL_BODY).name == "t"


# ---------------------------------------------------------------------------
# B. baseline solve
# ---------------------------------------------------------------------------

class TestBaselineSolve:
    def test_untouched_instance_is_feasible(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        status, _, _ = jm.solve(time_limit=30)
        assert status in ("OPTIMAL", "FEASIBLE")

    def test_evaluation_extracts_a_complete_assignment(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        ev, _core = solution.solve_and_evaluate(jm, [], time_limit=30)
        assert ev.status in ("OPTIMAL", "FEASIBLE")
        assert len(ev.classes) == len(small_instance.classes)
        for ca in ev.classes.values():
            assert ca.time_index is not None
            assert ca.room_id is not None

    def test_every_student_receives_each_requested_course(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        ev, _ = solution.solve_and_evaluate(jm, [], time_limit=30)
        assert ev.relaxation.unmet_course_demands == 0

    def test_efficiency_uses_instance_weights_only(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        ev, _ = solution.solve_and_evaluate(jm, [], time_limit=30)
        expected = 0.0
        for cid, ca in ev.classes.items():
            expected += small_instance.weight_time * ca.time_penalty
            expected += small_instance.weight_room * ca.room_penalty
        assert ev.efficiency.total == pytest.approx(expected)


# ---------------------------------------------------------------------------
# C. infeasibility induction
# ---------------------------------------------------------------------------

class TestInduction:
    def test_capacity_tighten_scales_and_is_reproducible(self, small_instance):
        a = capacity_tighten(small_instance, 0.5).instance
        b = capacity_tighten(small_instance, 0.5).instance
        assert [r.capacity for r in a.rooms.values()] == [r.capacity for r in b.rooms.values()]
        for rid, room in a.rooms.items():
            assert room.capacity <= small_instance.rooms[rid].capacity
            assert room.capacity >= 1

    def test_capacity_tighten_does_not_mutate_the_source(self, small_instance):
        before = [r.capacity for r in small_instance.rooms.values()]
        capacity_tighten(small_instance, 0.1)
        assert [r.capacity for r in small_instance.rooms.values()] == before

    def test_demand_broaden_is_seeded_and_reproducible(self, small_instance):
        a = demand_broaden(small_instance, 1, seed=3).instance
        b = demand_broaden(small_instance, 1, seed=3).instance
        assert {s: v.course_ids for s, v in a.students.items()} == {
            s: v.course_ids for s, v in b.students.items()
        }

    def test_threshold_search_returns_an_infeasible_parameter(self, infeasible_instance):
        inst, beta = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        status, _, _ = jm.solve(time_limit=30)
        assert status == "INFEASIBLE"
        assert 0.0 < beta <= 1.0


# ---------------------------------------------------------------------------
# D/E/F/G. diagnosis
# ---------------------------------------------------------------------------

class TestDiagnosis:
    def test_course_level_extracts_a_mus(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        r = Diagnoser(jm, call_time_limit=20, budget_seconds=180).diagnose("deletion")
        assert r.status == "MUS"
        assert r.mus_size > 0

    def test_a_mus_is_minimal_by_set_inclusion(self, infeasible_instance):
        """The defining property. Removing any member must restore feasibility."""
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        r = Diagnoser(jm, call_time_limit=20, budget_seconds=180).diagnose("deletion")
        assert r.status == "MUS"

        status, _, _ = jm.solve(assume=r.mus, time_limit=20)
        assert status == "INFEASIBLE", "the MUS itself must be infeasible"

        for k in r.mus:
            subset = [x for x in r.mus if x != k]
            st, _, _ = jm.solve(assume=subset, time_limit=20)
            assert st != "INFEASIBLE", f"{k} was not necessary; the set is not minimal"

    def test_student_level_also_extracts_a_mus_on_a_small_instance(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="student")
        r = Diagnoser(jm, call_time_limit=20, budget_seconds=240).diagnose("deletion")
        assert r.status == "MUS"

    def test_quickxplain_also_returns_a_genuine_mus(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        r = Diagnoser(jm, call_time_limit=20, budget_seconds=180).diagnose("quickxplain")
        assert r.status == "MUS"
        status, _, _ = jm.solve(assume=r.mus, time_limit=20)
        assert status == "INFEASIBLE"

    def test_explanation_is_domain_language_not_indices(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        d = Diagnoser(jm, call_time_limit=20, budget_seconds=180)
        r = d.diagnose("deletion")
        lines = d.explain(r.mus)
        assert lines
        for line in lines:
            assert any(w in line for w in ("student", "course", "section", "room"))

    def test_feasible_instance_reports_feasible_not_a_conflict(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        r = Diagnoser(jm, call_time_limit=20, budget_seconds=60).diagnose("deletion")
        assert r.status == "FEASIBLE"
        assert r.mus == []

    def test_two_level_runs_and_measures_both_stages(self, infeasible_instance):
        inst, _ = infeasible_instance
        res, jm = strategies.diagnose(
            inst,
            strategy=strategies.Granularity.TWO_LEVEL,
            call_time_limit=20,
            budget_seconds=300,
        )
        assert res.level_1 is not None
        assert res.level_1.seconds > 0
        d = res.as_dict()
        assert d["level_1_runtime"] is not None
        assert d["total_runtime"] >= d["level_1_runtime"]
        if res.level_2 is not None:
            assert res.implicated_courses
            assert d["level_2_runtime"] is not None

    def test_two_level_preserves_provenance(self, infeasible_instance):
        inst, _ = infeasible_instance
        res, jm = strategies.diagnose(
            inst, strategy=strategies.Granularity.TWO_LEVEL,
            call_time_limit=20, budget_seconds=300,
        )
        final = res.final
        assert final is not None
        for key in final.mus_keys:
            assert key in jm.relaxables, "conflict keys must resolve in the returned model"


# ---------------------------------------------------------------------------
# H. hitting set
# ---------------------------------------------------------------------------

class TestHittingSet:
    def test_hits_every_set(self):
        sets = [["a", "b"], ["b", "c"], ["c", "d"]]
        h = mcs.minimum_hitting_set(sets)
        assert h is not None
        for s in sets:
            assert set(h) & set(s)

    def test_is_minimum_cardinality(self):
        sets = [["a", "b"], ["b", "c"], ["c", "d"]]
        h = mcs.minimum_hitting_set(sets)
        assert len(h) == 2          # {b, c} suffices

    def test_empty_family_needs_no_hitting_set(self):
        assert mcs.minimum_hitting_set([]) == []

    def test_blocking_forces_a_different_answer(self):
        sets = [["a", "b"]]
        first = mcs.minimum_hitting_set(sets)
        second = mcs.minimum_hitting_set(sets, blocked=[frozenset(first)])
        assert second is not None
        assert set(second) != set(first)

    def test_greedy_fallback_also_hits_every_set(self):
        sets = [["a", "b"], ["b", "c"], ["d"]]
        h = mcs.greedy_hitting_set(sets)
        for s in sets:
            assert set(h) & set(s)


# ---------------------------------------------------------------------------
# I/J. MCS generation and minimality
# ---------------------------------------------------------------------------

class TestRepairGeneration:
    @pytest.fixture(scope="class")
    def generated(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        res = mcs.generate(
            jm, max_candidates=2, budget_seconds=300, call_time_limit=20, verify=True
        )
        return res, jm

    def test_at_least_one_repair_is_generated(self, generated):
        res, _ = generated
        assert res.n_candidates >= 1, f"no repair generated: {res.stop_reason}"

    def test_every_repair_actually_restores_feasibility(self, generated):
        res, jm = generated
        for cand in res.candidates:
            assume = [k for k in jm.relaxables if k not in set(cand.keys)]
            status, _, _ = jm.solve(assume=assume, time_limit=20)
            assert status in ("OPTIMAL", "FEASIBLE")

    def test_minimality_is_verified_not_assumed(self, generated):
        res, _ = generated
        for cand in res.candidates:
            assert cand.minimality.verified
            assert cand.minimality.solver_calls == cand.cardinality
            assert cand.is_minimal
            assert not cand.minimality.redundant

    def test_every_member_is_demonstrably_necessary(self, generated):
        res, jm = generated
        cand = res.candidates[0]
        for k in cand.keys:
            restored = [x for x in cand.keys if x != k]
            assume = [a for a in jm.relaxables if a not in set(restored)]
            status, _, _ = jm.solve(assume=assume, time_limit=20)
            assert status == "INFEASIBLE", f"{k} was not necessary"

    def test_stop_reason_distinguishes_budget_from_exhaustion(self, generated):
        res, _ = generated
        assert res.stop_reason in (
            "candidate_limit_reached",
            "budget_seconds_exhausted",
            "hitting_sets_exhausted",
            "repeated_duplicates",
            "could_not_extract_further_conflict",
            "completed",
        )
        # only an emptied hitting-set search may claim exhaustion
        if res.stop_reason != "hitting_sets_exhausted":
            assert res.exhaustive is False, (
                f"stop_reason {res.stop_reason!r} must not claim complete enumeration"
            )

    def test_unverified_candidate_is_never_labelled_minimal(self):
        cand = mcs.RepairCandidate(
            ordinal=0,
            keys=["x"],
            feasible=True,
            minimality=mcs.MinimalityReport(verified=False, minimal=True),
        )
        assert cand.is_minimal is False

    def test_feasible_instance_yields_no_repairs(self, small_instance):
        jm = JointModel(small_instance, demand_granularity="course")
        res = mcs.generate(jm, max_candidates=1, budget_seconds=60, call_time_limit=20)
        assert res.n_candidates == 0
        assert res.stop_reason == "instance_feasible"


# ---------------------------------------------------------------------------
# K. incidence
# ---------------------------------------------------------------------------

class TestIncidence:
    @pytest.fixture(scope="class")
    def repaired(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        res = mcs.generate(jm, max_candidates=1, budget_seconds=300, call_time_limit=20)
        assert res.n_candidates >= 1
        cand = res.candidates[0]
        ev, _ = solution.solve_and_evaluate(jm, cand.keys, time_limit=30)
        return jm, cand, ev

    def test_vector_covers_every_student(self, repaired, infeasible_instance):
        jm, _cand, ev = repaired
        vec = incidence.compute(jm, ev)
        inst, _ = infeasible_instance
        assert len(vec.students) == len(inst.students)

    def test_burden_is_non_negative(self, repaired):
        jm, _c, ev = repaired
        vec = incidence.compute(jm, ev)
        assert all(s.burden >= 0 for s in vec.students)

    def test_some_student_actually_bears_the_repair(self, repaired):
        jm, _c, ev = repaired
        vec = incidence.compute(jm, ev)
        assert vec.total > 0, "a repair that burdens nobody would be suspicious"
        assert vec.affected_count >= 1

    def test_constants_are_parameters_and_scale_the_result(self, repaired):
        jm, _c, ev = repaired
        base = incidence.compute(jm, ev, incidence.AttributionConstants())
        doubled = incidence.compute(
            jm,
            ev,
            incidence.AttributionConstants(
                theta_limit=2.0, theta_room_capacity=2.0,
                theta_availability=2.0, theta_demand=2.0,
            ),
        )
        assert doubled.total == pytest.approx(2.0 * base.total)

    def test_contributions_name_their_source(self, repaired):
        jm, _c, ev = repaired
        vec = incidence.compute(jm, ev)
        affected = [s for s in vec.students if s.burden > 0]
        assert affected
        for s in affected:
            for c in s.contributions:
                assert c.source
                assert c.family

    def test_constants_are_recorded_on_the_vector(self, repaired):
        jm, _c, ev = repaired
        k = incidence.AttributionConstants(theta_demand=3.5)
        vec = incidence.compute(jm, ev, k)
        assert vec.constants.as_dict()["theta_demand"] == 3.5


# ---------------------------------------------------------------------------
# L. OWA
# ---------------------------------------------------------------------------

class TestOWA:
    def test_uniform_weights_equal_the_arithmetic_mean(self):
        v = [3.0, 1.0, 4.0, 1.0, 5.0]
        w = equity.build_weights(len(v), equity.WeightScheme.UNIFORM)
        assert equity.owa(v, w) == pytest.approx(sum(v) / len(v))

    def test_worst_case_vector_equals_the_maximum(self):
        v = [3.0, 1.0, 4.0, 1.0, 5.0]
        w = equity.build_weights(len(v), equity.WeightScheme.WORST_CASE)
        assert equity.owa(v, w) == pytest.approx(max(v))

    def test_decreasing_weights_lie_between_mean_and_max(self):
        v = [3.0, 1.0, 4.0, 1.0, 5.0]
        w = equity.build_weights(len(v), equity.WeightScheme.DECREASING)
        value = equity.owa(v, w)
        assert sum(v) / len(v) <= value <= max(v)

    def test_decreasing_weights_are_actually_decreasing(self):
        w = equity.build_weights(6, equity.WeightScheme.DECREASING)
        assert all(w[i] >= w[i + 1] for i in range(len(w) - 1))

    def test_equitable_transfer_does_not_decrease_owa(self):
        """Moving burden from a less affected to a more affected student."""
        w = equity.build_weights(4, equity.WeightScheme.DECREASING)
        before = equity.owa([5.0, 3.0, 1.0, 1.0], w)
        after = equity.owa([6.0, 2.0, 1.0, 1.0], w)
        assert after >= before

    def test_weights_must_be_non_negative_and_sum_to_one(self):
        with pytest.raises(ValueError):
            equity.validate_weights([0.5, 0.6])
        with pytest.raises(ValueError):
            equity.validate_weights([-0.1, 1.1])
        with pytest.raises(ValueError):
            equity.validate_weights([])

    def test_custom_weights_are_validated(self):
        with pytest.raises(ValueError):
            equity.build_weights(3, equity.WeightScheme.CUSTOM, [0.5, 0.5, 0.5])
        w = equity.build_weights(3, equity.WeightScheme.CUSTOM, [0.5, 0.3, 0.2])
        assert equity.owa([1.0, 2.0, 3.0], w) == pytest.approx(0.5 * 3 + 0.3 * 2 + 0.2 * 1)

    def test_length_mismatch_is_rejected(self):
        with pytest.raises(ValueError):
            equity.owa([1.0, 2.0], [1.0])

    def test_theta_k_is_the_sum_of_the_k_largest(self):
        assert equity.theta_k([5.0, 1.0, 3.0, 2.0], 2) == pytest.approx(8.0)
        assert equity.theta_k([5.0, 1.0], 0) == 0.0

    def test_gini_is_zero_for_a_flat_vector(self):
        assert equity.gini([2.0, 2.0, 2.0]) == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# M. lambda objective
# ---------------------------------------------------------------------------

class TestLambdaObjective:
    def test_lambda_zero_is_pure_efficiency(self):
        assert equity.combined_objective(10.0, 99.0, 0.0) == pytest.approx(10.0)

    def test_lambda_one_is_pure_equity(self):
        assert equity.combined_objective(10.0, 99.0, 1.0) == pytest.approx(99.0)

    def test_lambda_half_is_the_midpoint(self):
        assert equity.combined_objective(10.0, 20.0, 0.5) == pytest.approx(15.0)

    def test_lambda_outside_the_unit_interval_is_rejected(self):
        with pytest.raises(ValueError):
            equity.combined_objective(1.0, 1.0, 1.5)
        with pytest.raises(ValueError):
            equity.combined_objective(1.0, 1.0, -0.1)

    def test_evaluation_records_every_required_field(self):
        ev = equity.evaluate([4.0, 1.0, 1.0, 0.0], efficiency=12.0, lambda_value=0.3)
        d = ev.as_dict()
        for field_name in (
            "lambda", "owa_value", "efficiency_value", "combined_value",
            "worst_case_incidence", "gini", "tail_levels",
        ):
            assert field_name in d
        assert ev.worst_case_incidence == 4.0
        assert ev.mean_incidence == pytest.approx(1.5)

    def test_empty_incidence_is_rejected(self):
        with pytest.raises(ValueError):
            equity.evaluate([], efficiency=1.0, lambda_value=0.0)


# ---------------------------------------------------------------------------
# N. PoER
# ---------------------------------------------------------------------------

class TestPoER:
    def test_ordinary_case(self):
        r = equity.price_of_equitable_repair(12.0, 10.0)
        assert r.status == equity.PoERStatus.OK
        assert r.value == pytest.approx(0.2)

    def test_zero_baseline_is_undefined_not_infinite(self):
        r = equity.price_of_equitable_repair(5.0, 0.0)
        assert r.status == equity.PoERStatus.UNDEFINED_ZERO_BASELINE
        assert r.value is None

    def test_missing_input_is_not_available(self):
        r = equity.price_of_equitable_repair(None, 10.0)
        assert r.status == equity.PoERStatus.NOT_AVAILABLE
        assert r.value is None

    def test_never_returns_nan_or_infinity(self):
        for a, b in [(1.0, 0.0), (0.0, 0.0), (None, None), (1e308, 1e-320)]:
            r = equity.price_of_equitable_repair(a, b)
            if r.value is not None:
                assert math.isfinite(r.value)

    def test_identical_cost_gives_zero_price(self):
        r = equity.price_of_equitable_repair(10.0, 10.0)
        assert r.value == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Regression protection for the measured development findings
# ---------------------------------------------------------------------------

class TestRegressionOfMeasuredFindings:
    """These guard the findings recorded in docs/solver-integration.md.

    They assert the qualitative shape of what was measured, not exact timings,
    which are machine-dependent. If one fails, that is a result to investigate
    and report — not a number to adjust.
    """

    def test_cpsat_core_is_not_meaningfully_reduced(self, infeasible_instance):
        """Finding: SufficientAssumptionsForInfeasibility returned the entire
        assumption set on every instance tested. Minimisation does all the work."""
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        assume = list(jm.relaxables)
        status, _, core = jm.solve(assume=assume, time_limit=20)
        assert status == "INFEASIBLE"
        assert len(core) >= 0.5 * len(assume), (
            "CP-SAT now reduces the core substantially; the development finding "
            "has changed and should be re-measured and reported"
        )

    def test_course_granularity_is_substantially_smaller(self, infeasible_instance):
        """Finding: course-level relaxation is far smaller than student-level."""
        inst, _ = infeasible_instance
        course = JointModel(inst, demand_granularity="course")
        student = JointModel(inst, demand_granularity="student")
        assert len(course.relaxables) < len(student.relaxables)

    def test_two_level_narrows_the_relaxable_set_versus_flat_student(
        self, infeasible_instance
    ):
        """Finding: two-level is the compromise — refinement is restricted to the
        implicated courses, so it stays smaller than flat student granularity."""
        inst, _ = infeasible_instance
        res, jm2 = strategies.diagnose(
            inst, strategy=strategies.Granularity.TWO_LEVEL,
            call_time_limit=20, budget_seconds=300,
        )
        flat = JointModel(inst, demand_granularity="student")
        if res.level_2 is not None:
            assert len(jm2.relaxables) <= len(flat.relaxables)

    def test_hard_clash_remains_the_default(self, small_instance):
        """The divergence from ITC-2019 that makes instances genuinely infeasible."""
        jm = JointModel(small_instance)
        assert jm.hard_clash is True

    def test_four_relaxable_families_and_key_format_unchanged(self, small_instance):
        from equitab_solver.model import ALL_FAMILIES

        assert set(ALL_FAMILIES) == {
            "class_limit", "room_capacity", "availability", "course_demand",
        }
        jm = JointModel(small_instance, demand_granularity="course")
        for key, r in jm.relaxables.items():
            assert key.startswith(f"{r.family}::"), "restrict_to depends on this format"


class TestNoDuplicateRepairs:
    """Regression: blocking a correction set forces a larger hitting set, which
    shrinking can collapse back onto one already reported. Each candidate must
    be distinct."""

    def test_candidates_are_pairwise_distinct(self, infeasible_instance):
        inst, _ = infeasible_instance
        jm = JointModel(inst, demand_granularity="course")
        res = mcs.generate(
            jm, max_candidates=3, budget_seconds=300, call_time_limit=20, verify=True
        )
        signatures = [frozenset(c.keys) for c in res.candidates]
        assert len(signatures) == len(set(signatures)), (
            f"duplicate repair candidates: {[sorted(s) for s in signatures]}"
        )


class TestConflictProvenanceSurvivesBothLevels:
    """Regression: the two-level strategy builds a different model per level, so
    level-1 keys do not exist in the refined model. Provenance must be captured
    per level or level-1 members are silently dropped when persisted."""

    def test_every_mus_key_has_provenance_at_its_own_level(self, infeasible_instance):
        inst, _ = infeasible_instance
        res, _jm = strategies.diagnose(
            inst, strategy=strategies.Granularity.TWO_LEVEL,
            call_time_limit=20, budget_seconds=300,
        )
        for level in (res.level_1, res.level_2):
            if level is None or level.status != "MUS":
                continue
            assert len(level.mus_provenance) == level.mus_size, (
                f"{level.granularity}: {len(level.mus_provenance)} provenance records "
                f"for a MUS of {level.mus_size} — members would be dropped"
            )
            for p in level.mus_provenance:
                assert p["description"]
                assert p["family"] in (
                    "class_limit", "room_capacity", "availability", "course_demand",
                )
