"""
Tests for the experimental evaluation engine.

These verify that the engine measures what it says it measures and refuses to
overstate anything. They are not experimental findings: the instances are tiny
synthetic ones chosen so the suite finishes quickly.

Thirteen areas are covered, one group per area:

   1. configuration validation and refusal
   2. the cross product of cells, including lambda sensitivity
   3. instance provisioning and fingerprints
   4. benchmark refusal (missing file, unparsed file)
   5. induction recorded and reproducible
   6. all five methods run and produce the shared columns
   7. B1's minimality is measured, not assumed
   8. B2 claims no minimality
   9. B4 is genuinely sequential
  10. truncation, exhaustiveness and stop reasons
  11. record and summary honesty: nulls, caveats, retained failures
  12. PoER needs a baseline and says so when it has none
  13. the runner end to end, including reproducibility metadata
"""

from __future__ import annotations

import json
import os

import pytest

from experiments import config as config_mod
from experiments import instances as instances_mod
from experiments import methods as methods_mod
from experiments import record as record_mod
from experiments import runner as runner_mod
from experiments import summarize as summarize_mod


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

TINY_GEN = {
    "n_courses": 3,
    "sections_per_course": 2,
    "n_students": 12,
    "courses_per_student": 2,
    "n_rooms": 2,
    "room_capacity": 10,
    "class_limit": 10,
    "n_periods": 2,
    "seed": 3,
}

TINY_BUDGETS = config_mod.Budgets(
    solve_time_limit_seconds=10.0,
    call_time_limit_seconds=8.0,
    diagnosis_budget_seconds=25.0,
    repair_budget_seconds=25.0,
    max_candidates=3,
    duplicate_patience=4,
)


def tiny_spec(beta: float = 0.4, label: str = "tiny") -> config_mod.InstanceSpec:
    return config_mod.InstanceSpec(
        label=label,
        source="synthetic",
        generator=dict(TINY_GEN),
        induction_method="capacity_tighten",
        induction_parameter=beta,
    )


@pytest.fixture(scope="module")
def tiny():
    return instances_mod.provision(tiny_spec())


def ctx_for(method: str, pi, lam=None, gran="course", ablation=config_mod.ABLATION_NONE):
    return methods_mod.MethodContext(
        instance=pi.instance,
        method=method,
        granularity=gran,
        diagnosis_method="deletion",
        lambda_value=lam,
        owa_scheme="decreasing",
        custom_weights=None,
        attribution_constants={
            "theta_limit": 1.0,
            "theta_room_capacity": 1.0,
            "theta_availability": 1.0,
            "theta_demand": 1.0,
        },
        elastic_weights=dict(config_mod.DEFAULT_ELASTIC_WEIGHTS),
        budgets=TINY_BUDGETS,
        workers=2,
        ablation=ablation,
    )


# ---------------------------------------------------------------------------
# 1. configuration validation
# ---------------------------------------------------------------------------

class TestConfigValidation:
    def test_requires_name_instances_and_methods(self):
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict({})
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict({"name": "x", "methods": ["proposed_mcs_owa"]})
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {"name": "x", "instances": [{"label": "a", "source": "synthetic",
                                             "generator": {"n_students": 4}}]}
            )

    def test_rejects_unknown_method_and_out_of_range_lambda(self):
        base = {
            "name": "x",
            "instances": [{"label": "a", "source": "synthetic",
                           "generator": {"n_students": 4}}],
        }
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict({**base, "methods": ["not_a_method"]})
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {**base, "methods": ["proposed_mcs_owa"], "lambdas": [1.5]}
            )

    def test_induction_requires_an_explicit_parameter(self):
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {
                    "name": "x",
                    "methods": ["proposed_mcs_owa"],
                    "instances": [
                        {
                            "label": "a",
                            "source": "synthetic",
                            "generator": {"n_students": 4},
                            "induction": {"method": "capacity_tighten"},
                        }
                    ],
                }
            )

    def test_unknown_budget_key_is_refused_not_ignored(self):
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {
                    "name": "x",
                    "methods": ["proposed_mcs_owa"],
                    "instances": [{"label": "a", "source": "synthetic",
                                   "generator": {"n_students": 4}}],
                    "budgets": {"max_seconds": 10},
                }
            )

    def test_ablation_labels_cannot_disagree_with_what_runs(self):
        base = {
            "name": "x",
            "methods": ["proposed_mcs_owa"],
            "instances": [{"label": "a", "source": "synthetic",
                           "generator": {"n_students": 4}}],
        }
        # A1 IS lambda zero; carrying other lambdas would make the label a lie
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {**base, "ablation": "a1_lambda_zero", "lambdas": [0.0, 0.5]}
            )
        # A4 removes two-level; it cannot also run two-level
        with pytest.raises(config_mod.ConfigError):
            config_mod.from_dict(
                {
                    **base,
                    "ablation": "a4_two_level_disabled",
                    "granularities": ["course", "two_level"],
                }
            )

    def test_shipped_configs_all_load(self):
        base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "configs"
        )
        names = [n for n in sorted(os.listdir(base)) if n.endswith(".yaml")]
        assert names, "no shipped configurations found"
        for name in names:
            cfg = config_mod.load(os.path.join(base, name))
            assert cfg.cells(), f"{name} expands to no cells"

    def test_benchmark_template_is_not_a_runnable_config(self):
        base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "configs"
        )
        template = os.path.join(base, "benchmark_itc2019.yaml.template")
        assert os.path.isfile(template), "the ITC-2019 template must stay present"
        # It must NOT be picked up as a runnable .yaml configuration.
        assert not template.endswith(".yaml")


# ---------------------------------------------------------------------------
# 2. the cross product
# ---------------------------------------------------------------------------

class TestCells:
    def test_only_the_proposed_method_is_crossed_with_lambda(self):
        cfg = config_mod.from_dict(
            {
                "name": "x",
                "instances": [{"label": "a", "source": "synthetic",
                               "generator": {"n_students": 4}}],
                "methods": list(record_mod.ALL_METHODS),
                "lambdas": [0.0, 0.5, 1.0],
            }
        )
        cells = cfg.cells()
        lam_by_method = {}
        for c in cells:
            lam_by_method.setdefault(c["method"], []).append(c["lambda_value"])
        assert lam_by_method[record_mod.METHOD_PROPOSED] == [0.0, 0.5, 1.0]
        for m in record_mod.ALL_METHODS:
            if m != record_mod.METHOD_PROPOSED:
                # recorded as null, not as a fabricated zero, and run once
                assert lam_by_method[m] == [None]

    def test_repeats_and_granularities_multiply(self):
        cfg = config_mod.from_dict(
            {
                "name": "x",
                "instances": [{"label": "a", "source": "synthetic",
                               "generator": {"n_students": 4}}],
                "methods": ["proposed_mcs_owa"],
                "lambdas": [0.0, 1.0],
                "granularities": ["course", "student"],
                "repeats": 2,
            }
        )
        assert len(cfg.cells()) == 1 * 1 * 2 * 2 * 2


# ---------------------------------------------------------------------------
# 3. provisioning and fingerprints
# ---------------------------------------------------------------------------

class TestProvisioning:
    def test_synthetic_is_deterministic_and_not_labelled_benchmark(self):
        a = instances_mod.provision(tiny_spec())
        b = instances_mod.provision(tiny_spec())
        assert a.fingerprint == b.fingerprint
        assert a.summary == b.summary
        assert a.is_benchmark is False
        assert a.source == "synthetic"
        assert any("not the ITC-2019 benchmark" in n for n in a.notes)

    def test_fingerprint_covers_the_induction_not_just_the_base(self):
        a = instances_mod.provision(tiny_spec(beta=0.4))
        b = instances_mod.provision(tiny_spec(beta=0.3))
        assert a.fingerprint != b.fingerprint

    def test_provisioning_does_not_compute_the_expensive_summary(self):
        """The one thing that stops this regressing silently.

        Instance.summary() calls conflict_pairs(), which on the official
        pu-proj-fal19 took 98 s of a 102 s load. Provisioning must not touch
        it; the first caller that wants it pays, once.
        """
        pi = instances_mod.provision(tiny_spec())
        assert pi._summary is None, "provisioning computed the summary eagerly"

        # and the value, when asked for, is exactly Instance.summary()
        expected = pi.instance.summary()
        assert pi.summary == expected
        assert pi._summary is not None                  # now cached
        assert pi.summary is pi.compute_summary()       # idempotent, same object

    def test_induction_invalidates_a_cached_summary(self):
        """induce() replaces the instance, so a cached summary is stale."""
        base = instances_mod.build_synthetic("tiny", dict(TINY_GEN))
        _ = base.summary                                 # force the cache
        assert base._summary is not None
        pi = instances_mod.induce(base, tiny_spec(beta=0.4))
        assert pi._summary is None, "stale summary survived induction"
        assert pi.summary == pi.instance.summary()

    def test_conflict_pairs_is_unchanged_by_the_deferral(self):
        """Whatever genuinely needs the pairs still gets the same number."""
        pi = instances_mod.provision(tiny_spec())
        direct = len(pi.instance.conflict_pairs())
        assert pi.summary["conflict_pairs"] == direct
        from equitab_solver.model import JointModel

        jm = JointModel(pi.instance, demand_granularity="course")
        assert len(jm.q) == direct
        assert jm.stats()["q_vars"] == direct

    def test_unknown_generator_key_is_refused(self):
        spec = tiny_spec()
        spec.generator = {**TINY_GEN, "nonexistent_knob": 1}
        with pytest.raises(instances_mod.InstanceRefused):
            instances_mod.provision(spec)


# ---------------------------------------------------------------------------
# 4. benchmark refusal
# ---------------------------------------------------------------------------

class TestBenchmarkRefusal:
    def test_missing_benchmark_file_is_refused(self):
        spec = config_mod.InstanceSpec(
            label="itc", source="benchmark", path="does/not/exist.xml"
        )
        with pytest.raises(instances_mod.InstanceRefused) as exc:
            instances_mod.provision(spec)
        assert "ITC-2019" in str(exc.value)

    def test_a_file_with_schema_problems_is_refused_not_warned(self, tmp_path):
        # a well-formed but empty problem: validate_parse will object
        path = tmp_path / "empty.xml"
        path.write_text(
            '<problem name="e" nrDays="5" nrWeeks="1" slotsPerDay="288">'
            '<optimization time="1" room="1" distribution="1" student="1"/>'
            "</problem>",
            encoding="utf-8",
        )
        spec = config_mod.InstanceSpec(
            label="itc", source="benchmark", path=str(path)
        )
        with pytest.raises(instances_mod.InstanceRefused) as exc:
            instances_mod.provision(spec)
        assert "cannot be reported as an ITC-2019 result" in str(exc.value)


# ---------------------------------------------------------------------------
# 5. induction is recorded
# ---------------------------------------------------------------------------

class TestInduction:
    def test_capacity_tighten_is_recorded_with_its_parameter(self, tiny):
        assert tiny.induction_method == "capacity_tighten"
        assert tiny.induction_parameter == pytest.approx(0.4)
        assert "beta=0.400" in (tiny.induction_description or "")

    def test_demand_broaden_is_seeded_and_reproducible(self):
        spec = config_mod.InstanceSpec(
            label="broad",
            source="synthetic",
            generator=dict(TINY_GEN),
            induction_method="demand_broaden",
            induction_parameter=1,
            induction_seed=5,
        )
        a = instances_mod.provision(spec)
        b = instances_mod.provision(spec)
        assert a.fingerprint == b.fingerprint
        assert {s.id: tuple(s.course_ids) for s in a.instance.students.values()} == {
            s.id: tuple(s.course_ids) for s in b.instance.students.values()
        }

    def test_no_induction_is_flagged_as_nothing_to_diagnose(self):
        spec = config_mod.InstanceSpec(
            label="plain", source="synthetic", generator=dict(TINY_GEN)
        )
        pi = instances_mod.provision(spec)
        assert pi.induction_method == "none"
        assert any("nothing to diagnose" in n for n in pi.notes)


# ---------------------------------------------------------------------------
# 6. all five methods produce the shared columns
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method", list(record_mod.ALL_METHODS))
def test_every_method_runs_and_fills_the_shared_columns(tiny, method):
    lam = 0.5 if method == record_mod.METHOD_PROPOSED else None
    out = methods_mod.run(ctx_for(method, tiny, lam=lam))
    assert out.status in record_mod.ALL_STATUSES
    assert out.notes, "every method must state what it is and is not"
    if out.status == record_mod.STATUS_COMPLETED:
        assert out.selected_cardinality is not None
        assert out.selected_keys is not None
        assert out.evaluation is not None
        assert out.incidence is not None
        assert out.equity is not None
        # the equity figures are measured for every method, so the comparison
        # columns are produced identically however the repair was chosen
        assert out.equity.worst_case_incidence >= 0.0
        assert len(out.incidence.values) == len(tiny.instance.students)


def test_lambda_insensitive_methods_say_lambda_does_not_enter_them(tiny):
    for method in record_mod.ALL_METHODS:
        if method == record_mod.METHOD_PROPOSED:
            continue
        out = methods_mod.run(ctx_for(method, tiny, lam=0.75))
        assert any("lambda" in n for n in out.notes)


# ---------------------------------------------------------------------------
# 7. B1 measures its own minimality
# ---------------------------------------------------------------------------

class TestB1:
    def test_b1_states_its_weights_are_a_modelling_choice(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B1, tiny))
        assert any("modelling choice" in n for n in out.notes)
        assert any("minimal under set inclusion" in n for n in out.notes)

    def test_b1_minimality_is_measured_or_left_unknown(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B1, tiny))
        if out.selected_cardinality and out.selected_cardinality <= 12:
            assert "b1_minimality" in out.extra
            assert out.extra["b1_minimality"]["verified"] in (True, False)
        else:
            assert out.verified_minimal is None

    def test_b1_requires_a_weight_for_every_family(self, tiny):
        ctx = ctx_for(record_mod.METHOD_B1, tiny)
        ctx.elastic_weights = {"class_limit": 1.0}
        with pytest.raises(ValueError):
            methods_mod.run(ctx)


# ---------------------------------------------------------------------------
# 8. B2 claims nothing
# ---------------------------------------------------------------------------

class TestB2:
    def test_b2_claims_no_minimality_and_says_cpsat_has_no_repair_routine(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B2, tiny))
        assert out.verified_minimal is None
        assert any("no feasibility-repair utility" in n for n in out.notes)
        assert any("unknown rather than false" in n for n in out.notes)

    def test_b2_relaxes_at_least_as_much_as_b1(self, tiny):
        b1 = methods_mod.run(ctx_for(record_mod.METHOD_B1, tiny))
        b2 = methods_mod.run(ctx_for(record_mod.METHOD_B2, tiny))
        if b1.selected_cardinality is not None and b2.selected_cardinality is not None:
            # B2 expresses no preference, so it has no reason to relax less
            assert b2.selected_cardinality >= b1.selected_cardinality


# ---------------------------------------------------------------------------
# 9. B4 is genuinely sequential
# ---------------------------------------------------------------------------

class TestB4:
    def test_stage_a_cannot_see_a_single_student(self, tiny):
        stripped = methods_mod._timetable_only(tiny.instance)
        assert stripped.students == {}
        assert tiny.instance.students, "the original must be unchanged"

    def test_b4_pins_the_timetable_before_sectioning(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B4, tiny))
        assert out.extra["b4_stage_a_status"] in ("OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN")
        if out.extra["b4_stage_a_status"] in ("OPTIMAL", "FEASIBLE"):
            assert out.extra["b4_pinned_classes"] == len(tiny.instance.classes)
        assert any("sequential by construction" in n for n in out.notes)


# ---------------------------------------------------------------------------
# 10. truncation and exhaustiveness
# ---------------------------------------------------------------------------

class TestTruncation:
    def test_non_exhaustive_generation_sets_truncated_and_explains_it(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B3, tiny))
        if out.generation is not None and not out.generation.exhaustive:
            assert out.truncated is True
            assert any("observed minimum, not the minimum" in n for n in out.notes)

    def test_only_exhausted_hitting_sets_may_claim_exhaustiveness(self, tiny):
        out = methods_mod.run(ctx_for(record_mod.METHOD_B3, tiny))
        gen = out.generation
        if gen is not None and gen.exhaustive:
            assert gen.stop_reason in ("hitting_sets_exhausted", "instance_feasible")

    def test_a_feasible_instance_is_a_result_not_a_failure(self):
        spec = config_mod.InstanceSpec(
            label="feasible", source="synthetic", generator=dict(TINY_GEN)
        )
        pi = instances_mod.provision(spec)
        out = methods_mod.run(ctx_for(record_mod.METHOD_PROPOSED, pi, lam=0.5))
        assert out.status in (
            record_mod.STATUS_FEASIBLE_NO_REPAIR,
            record_mod.STATUS_COMPLETED,
        )
        if out.status == record_mod.STATUS_FEASIBLE_NO_REPAIR:
            assert out.selected_cardinality is None  # null, not zero


# ---------------------------------------------------------------------------
# 11. record and summary honesty
# ---------------------------------------------------------------------------

class TestRecordHonesty:
    def test_every_measured_field_defaults_to_none(self):
        r = record_mod.ExperimentRecord(
            record_id="r", experiment_id="e", config_name="c",
            method=record_mod.METHOD_PROPOSED,
        )
        for name in (
            "selected_cardinality", "efficiency_value", "owa_value",
            "worst_incidence", "gini", "level_1_mus_size", "poer_value",
            "n_candidates", "repair_exhaustive", "repair_verified_minimal",
        ):
            assert getattr(r, name) is None, f"{name} must default to None, not 0"
        assert r.instance_is_benchmark is False
        assert r.truncated is False

    def test_round_trips_through_json(self):
        r = record_mod.ExperimentRecord(
            record_id="r", experiment_id="e", config_name="c",
            method=record_mod.METHOD_B1, selected_cardinality=3,
        )
        r.note("something worth keeping")
        back = record_mod.ExperimentRecord.from_dict(json.loads(r.to_json()))
        assert back.selected_cardinality == 3
        assert back.notes == ["something worth keeping"]

    def test_caveats_name_the_absence_of_benchmark_results(self):
        r = record_mod.ExperimentRecord(
            record_id="r", experiment_id="e", config_name="c",
            method=record_mod.METHOD_PROPOSED, status=record_mod.STATUS_COMPLETED,
        )
        caveats = summarize_mod.caveats([r])
        assert any("Nothing here is a benchmark result" in c for c in caveats)
        assert any("No record in this summary came from an ITC-2019" in c for c in caveats)

    def test_timeouts_and_unrepaired_cells_are_retained_and_named(self):
        rs = [
            record_mod.ExperimentRecord(
                record_id="a", experiment_id="e", config_name="c",
                method=record_mod.METHOD_PROPOSED,
                status=record_mod.STATUS_TIMEOUT, truncated=True,
            ),
            record_mod.ExperimentRecord(
                record_id="b", experiment_id="e", config_name="c",
                method=record_mod.METHOD_PROPOSED,
                status=record_mod.STATUS_INFEASIBLE_UNREPAIRED,
            ),
        ]
        summary = summarize_mod.summarise(rs)
        assert summary["n_records"] == 2
        text = " ".join(summary["caveats"])
        assert "timed out" in text
        assert "remained infeasible" in text
        # and they appear in the comparison, not filtered out of it
        row = summary["comparison"][0]
        assert row["n_records"] == 2
        assert row["statuses"]["timeout"] == 1

    def test_aggregates_report_how_many_records_they_measured(self):
        rs = [
            record_mod.ExperimentRecord(
                record_id="a", experiment_id="e", config_name="c",
                method=record_mod.METHOD_PROPOSED,
                status=record_mod.STATUS_COMPLETED, efficiency_value=4.0,
            ),
            record_mod.ExperimentRecord(
                record_id="b", experiment_id="e", config_name="c",
                method=record_mod.METHOD_PROPOSED,
                status=record_mod.STATUS_TIMEOUT,
            ),
        ]
        row = summarize_mod.comparison_table(rs)[0]
        assert row["efficiency_value"]["n_measured"] == 1
        assert row["efficiency_value"]["mean"] == pytest.approx(4.0)
        assert row["n_records"] == 2

    def test_csv_writes_an_empty_cell_for_a_null_never_a_zero(self, tmp_path):
        r = record_mod.ExperimentRecord(
            record_id="r", experiment_id="e", config_name="c",
            method=record_mod.METHOD_PROPOSED, status=record_mod.STATUS_TIMEOUT,
        )
        path = str(tmp_path / "out.csv")
        summarize_mod.write_csv([r], path)
        import csv as _csv

        with open(path, newline="", encoding="utf-8") as fh:
            row = next(iter(_csv.DictReader(fh)))
        assert row["efficiency_value"] == ""
        assert row["selected_cardinality"] == ""


# ---------------------------------------------------------------------------
# 12. PoER
# ---------------------------------------------------------------------------

class TestPoER:
    def _rec(self, lam, eff, rid):
        return record_mod.ExperimentRecord(
            record_id=rid, experiment_id="e", config_name="c",
            method=record_mod.METHOD_PROPOSED, status=record_mod.STATUS_COMPLETED,
            diagnosis_granularity="course", instance_fingerprint="fp",
            lambda_value=lam, efficiency_value=eff,
        )

    def test_poer_is_relative_to_the_lambda_zero_record(self):
        rs = [self._rec(0.0, 10.0, "a"), self._rec(1.0, 12.0, "b")]
        summarize_mod.attach_poer(rs)
        assert rs[0].poer_value == pytest.approx(0.0)
        assert rs[1].poer_value == pytest.approx(0.2)
        assert rs[1].poer_status == "ok"

    def test_without_a_baseline_poer_is_not_available_not_zero(self):
        rs = [self._rec(1.0, 12.0, "b")]
        summarize_mod.attach_poer(rs)
        assert rs[0].poer_value is None
        assert rs[0].poer_status == "not_available"
        assert any("no baseline" in n for n in rs[0].notes)

    def test_lambda_insensitive_methods_get_no_poer(self):
        r = record_mod.ExperimentRecord(
            record_id="x", experiment_id="e", config_name="c",
            method=record_mod.METHOD_B1, status=record_mod.STATUS_COMPLETED,
            lambda_value=None, efficiency_value=9.0,
        )
        summarize_mod.attach_poer([r])
        assert r.poer_status == "not_available"
        assert any("no lambda in its objective" in n for n in r.notes)

    def test_a_flat_efficiency_across_lambda_is_explained_not_celebrated(self):
        rs = [self._rec(0.0, 3.0, "a"), self._rec(0.5, 3.0, "b"), self._rec(1.0, 3.0, "c")]
        caveats = summarize_mod.caveats(rs)
        assert any("insensitive" in c for c in caveats)


# ---------------------------------------------------------------------------
# 13. the runner
# ---------------------------------------------------------------------------

class TestRunner:
    def test_runs_end_to_end_and_records_reproducibility_metadata(self, tmp_path):
        cfg = config_mod.ExperimentConfig(
            name="unit_runner",
            instances=[tiny_spec()],
            methods=[record_mod.METHOD_B1, record_mod.METHOD_B3],
            lambdas=[0.5],
            granularities=["course"],
            budgets=TINY_BUDGETS,
        )
        art = runner_mod.run_experiment(
            cfg, out_root=str(tmp_path), base_dir=None, echo=False
        )
        assert len(art.records) == 2
        assert os.path.isfile(art.raw_path)
        assert os.path.isfile(art.log_path)
        assert os.path.isfile(art.summary_json_path)
        assert os.path.isfile(art.summary_csv_path)
        assert os.path.isfile(art.config_copy_path)

        # the configuration actually used is stored verbatim beside the results
        with open(art.config_copy_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        assert saved["config"]["name"] == "unit_runner"
        assert "environment" in saved

        for r in art.records:
            assert r.env is not None
            assert r.solver_name == "CP-SAT"
            assert r.solver_version  # the version that produced the number
            assert r.instance_fingerprint
            assert r.instance_is_benchmark is False
            assert r.started_at and r.finished_at
            assert r.wall_seconds is not None
            assert any("feasibility probe" in n for n in r.notes)

    def test_a_cell_that_raises_is_recorded_and_the_run_continues(self, tmp_path, monkeypatch):
        cfg = config_mod.ExperimentConfig(
            name="unit_error",
            instances=[tiny_spec()],
            methods=[record_mod.METHOD_B1, record_mod.METHOD_B3],
            lambdas=[0.5],
            granularities=["course"],
            budgets=TINY_BUDGETS,
        )
        real = methods_mod.run
        calls = {"n": 0}

        def flaky(ctx):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("deliberate failure")
            return real(ctx)

        monkeypatch.setattr(methods_mod, "run", flaky)
        art = runner_mod.run_experiment(
            cfg, out_root=str(tmp_path), base_dir=None, echo=False
        )
        assert len(art.records) == 2
        statuses = {r.status for r in art.records}
        assert record_mod.STATUS_ERROR in statuses
        bad = next(r for r in art.records if r.status == record_mod.STATUS_ERROR)
        assert "deliberate failure" in (bad.error_message or "")
        assert any("the run continued" in n for n in bad.notes)

    def test_records_are_persisted_per_cell_so_a_kill_keeps_them(self, tmp_path, monkeypatch):
        """A long sweep that is interrupted must keep the cells it measured."""
        cfg = config_mod.ExperimentConfig(
            name="unit_partial",
            instances=[tiny_spec()],
            methods=[record_mod.METHOD_B1, record_mod.METHOD_B3],
            lambdas=[0.5],
            granularities=["course"],
            budgets=TINY_BUDGETS,
        )
        real = methods_mod.run
        calls = {"n": 0}
        raw_seen = {}

        def interrupt_after_first(ctx):
            calls["n"] += 1
            if calls["n"] == 2:
                # by now the first cell's line must already be on disk
                raw = [
                    os.path.join(str(tmp_path), "raw", n)
                    for n in os.listdir(os.path.join(str(tmp_path), "raw"))
                ]
                raw_seen["lines"] = sum(
                    len(open(p, encoding="utf-8").read().strip().splitlines())
                    for p in raw
                )
                raise KeyboardInterrupt("simulated kill")
            return real(ctx)

        monkeypatch.setattr(methods_mod, "run", interrupt_after_first)
        with pytest.raises(KeyboardInterrupt):
            runner_mod.run_experiment(
                cfg, out_root=str(tmp_path), base_dir=None, echo=False
            )
        assert raw_seen["lines"] == 1

    def test_slicing_appends_to_one_results_file(self, tmp_path):
        cfg = config_mod.ExperimentConfig(
            name="unit_slice",
            instances=[tiny_spec()],
            methods=[record_mod.METHOD_B1, record_mod.METHOD_B3],
            lambdas=[0.5],
            granularities=["course"],
            budgets=TINY_BUDGETS,
        )
        kw = dict(
            out_root=str(tmp_path), base_dir=None, echo=False,
            experiment_id="slice01", stamp="20260101T0000Z",
        )
        a = runner_mod.run_experiment(cfg, from_cell=0, to_cell=1, **kw)
        b = runner_mod.run_experiment(cfg, from_cell=1, to_cell=2, **kw)
        assert a.raw_path == b.raw_path
        lines = open(a.raw_path, encoding="utf-8").read().strip().splitlines()
        assert len(lines) == 2
        # the summary covers the whole file, not just the last slice
        with open(b.summary_json_path, encoding="utf-8") as fh:
            summary = json.load(fh)
        assert summary["n_records"] == 2

    def test_the_probe_reports_when_induction_failed_to_make_it_infeasible(self, tmp_path):
        cfg = config_mod.ExperimentConfig(
            name="unit_probe",
            # beta = 0.95 barely tightens anything; the instance stays feasible
            instances=[tiny_spec(beta=0.95, label="loose")],
            methods=[record_mod.METHOD_B3],
            lambdas=[0.5],
            granularities=["course"],
            budgets=TINY_BUDGETS,
        )
        art = runner_mod.run_experiment(
            cfg, out_root=str(tmp_path), base_dir=None, echo=False
        )
        rec = art.records[0]
        if rec.status == record_mod.STATUS_FEASIBLE_NO_REPAIR:
            assert any("did NOT make this instance infeasible" in n for n in rec.notes)
            assert rec.selected_cardinality is None


# ---------------------------------------------------------------------------
# Phase 4A: the frozen protocol's own invariants
# ---------------------------------------------------------------------------

class TestFrozenOptimalityLanguage:
    """A truncated enumeration must never acquire an optimality label."""

    def test_truncation_caps_the_claim(self):
        from experiments.record import (
            SELECTION_BEST_OF_ENUMERATED,
            SELECTION_BEST_OF_EXHAUSTIVE,
            SELECTION_NONE,
            SELECTION_NOT_APPLICABLE,
            SELECTION_SINGLE_CANDIDATE,
            selection_basis,
        )
        # exhaustive and untruncated is the only route to an exhaustive claim
        assert selection_basis(
            n_candidates=3, exhaustive=True, truncated=False, selected=True
        ) == SELECTION_BEST_OF_EXHAUSTIVE
        # truncation anywhere caps it, even when the enumerator said exhaustive
        assert selection_basis(
            n_candidates=3, exhaustive=True, truncated=True, selected=True
        ) == SELECTION_BEST_OF_ENUMERATED
        # an unknown exhaustiveness is not an exhaustive one
        for exhaustive in (None, False):
            assert selection_basis(
                n_candidates=3, exhaustive=exhaustive, truncated=False, selected=True
            ) == SELECTION_BEST_OF_ENUMERATED
        # one candidate means the equity operator had nothing to choose between
        assert selection_basis(
            n_candidates=1, exhaustive=True, truncated=False, selected=True
        ) == SELECTION_SINGLE_CANDIDATE
        # no selection, and selection without enumeration
        assert selection_basis(selected=False) == SELECTION_NONE
        assert selection_basis(
            n_candidates=None, selected=True
        ) == SELECTION_NOT_APPLICABLE

    def test_no_input_combination_yields_a_proven_minimum(self):
        """No current method establishes minimum cardinality, so no call may
        return that label."""
        from itertools import product

        from experiments.record import SELECTION_PROVEN_MINIMUM, selection_basis

        for n, ex, tr, sel in product(
            [None, 0, 1, 2, 7], [None, True, False], [True, False], [True, False]
        ):
            assert selection_basis(
                n_candidates=n, exhaustive=ex, truncated=tr, selected=sel
            ) != SELECTION_PROVEN_MINIMUM

    def test_every_label_is_in_the_frozen_vocabulary(self):
        from itertools import product

        from experiments.record import ALL_SELECTION_BASES, selection_basis

        for n, ex, tr, sel in product(
            [None, 0, 1, 5], [None, True, False], [True, False], [True, False]
        ):
            assert selection_basis(
                n_candidates=n, exhaustive=ex, truncated=tr, selected=sel
            ) in ALL_SELECTION_BASES


class TestFrozenPopulations:
    def test_the_eight_zero_student_instances_are_named_not_derived(self):
        from experiments.runner import (
            POPULATION_STUDENT,
            POPULATION_ZERO_STUDENT,
            ZERO_STUDENT_INSTANCES,
            benchmark_population,
        )
        assert ZERO_STUDENT_INSTANCES == {
            "bet-sum18", "iku-fal17", "iku-spr18", "lums-fal17",
            "lums-spr18", "lums-sum17", "tg-fal17", "tg-spr18",
        }
        assert len(ZERO_STUDENT_INSTANCES) == 8
        assert benchmark_population(True, 0) == POPULATION_ZERO_STUDENT
        assert benchmark_population(True, 19) == POPULATION_STUDENT
        assert benchmark_population(False, 19) is None

    def test_the_scope_statement_is_a_single_frozen_string(self):
        from experiments.runner import MODELED_SUBSET, UNSUPPORTED_FEATURES
        assert MODELED_SUBSET == (
            "ITC-2019 instances under the EQUITAB modeled constraint subset"
        )
        for feature in ("itc_distribution_constraints", "room_travel_times",
                        "weight_distribution", "weight_student"):
            assert feature in UNSUPPORTED_FEATURES


class TestFrozenEncoding:
    def test_experiment_default_is_hybrid_and_solver_default_is_pairwise(self):
        from equitab_solver.model import JointModel
        from experiments.config import ExperimentConfig
        assert ExperimentConfig.__dataclass_fields__[
            "overlap_encoding"
        ].default == "hybrid"
        # the solver's own default is deliberately unchanged
        import inspect
        assert inspect.signature(
            JointModel.__init__
        ).parameters["overlap_encoding"].default == "pairwise"

    def test_an_unknown_encoding_is_refused_by_the_config(self):
        import pytest as _pytest

        from experiments.config import ConfigError, ExperimentConfig, InstanceSpec
        cfg = ExperimentConfig(
            name="x",
            instances=[InstanceSpec(label="i", source="synthetic",
                                    generator={"n_courses": 1})],
            methods=["proposed_mcs_owa"],
            overlap_encoding="lazy",
        )
        with _pytest.raises(ConfigError):
            cfg.validate()

    def test_the_diagnosis_strategy_honours_the_encoding(self):
        """The two-level strategy builds its own models; if it ignored the
        encoding, a record would claim hybrid while measuring pairwise."""
        import inspect

        from equitab_solver import strategies
        for fn in (strategies.diagnose, strategies._run_level):
            assert "overlap_encoding" in inspect.signature(fn).parameters


class TestProvenanceFlags:
    """A batch writes its own results file into the tree while it runs; that
    must not be reported as the code differing from the commit."""

    def test_dirty_means_tracked_modifications_only(self):
        import inspect

        from experiments import runner as runner_mod
        src = inspect.getsource(runner_mod.working_tree_dirty)
        assert "--untracked-files=no" in src, (
            "working_tree_dirty must exclude untracked paths, or every record "
            "after the first in a multi-slice batch is mislabelled"
        )

    def test_untracked_is_reported_separately(self):
        from experiments import runner as runner_mod
        assert callable(runner_mod.untracked_paths_present)
        assert "untracked" in runner_mod.RunArtifacts.__dataclass_fields__


# ---------------------------------------------------------------------------
# Phase 4A.5: the protocol amendment's own invariants
# ---------------------------------------------------------------------------

import os as _os

_CONFIG_DIR = _os.path.join(
    _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "configs"
)


def _load_cfg(name):
    from experiments import config as cfg_mod
    return cfg_mod.load(_os.path.join(_CONFIG_DIR, name))


class TestAmendmentInductionIsPreRegistered:
    PRIMARY = "benchmark_itc2019_repair_two_level.yaml"
    CONTROL = "benchmark_itc2019_repair_course_control.yaml"
    ZERO = "benchmark_itc2019_timetable_only.yaml"

    def test_beta_is_fixed_at_0_9_for_every_instance(self):
        for name in (self.PRIMARY, self.CONTROL):
            cfg = _load_cfg(name)
            assert len(cfg.instances) == 28, name
            betas = {s.induction_parameter for s in cfg.instances}
            methods = {s.induction_method for s in cfg.instances}
            seeds = {s.induction_seed for s in cfg.instances}
            assert betas == {0.9}, (name, betas)
            assert methods == {"capacity_tighten"}, (name, methods)
            assert seeds == {0}, (name, seeds)

    def test_the_zero_student_config_induces_nothing(self):
        cfg = _load_cfg(self.ZERO)
        assert len(cfg.instances) == 8
        assert {s.induction_method for s in cfg.instances} == {"none"}

    def test_every_method_sees_the_same_induced_instance(self):
        """Induction is a property of the instance, not of the method, so one
        method cannot receive a different beta from another."""
        cfg = _load_cfg(self.PRIMARY)
        assert len(cfg.methods) == 5
        for spec in cfg.instances:
            assert spec.induction_parameter == 0.9
            assert spec.induction_method == "capacity_tighten"

    def test_induction_metadata_serialises_on_a_record(self):
        from experiments.record import ExperimentRecord
        rec = ExperimentRecord(
            record_id="r", experiment_id="e", config_name="c", method="m",
            induction_method="capacity_tighten", induction_parameter=0.9,
            induction_beta=0.9, induction_seed=0,
            pre_induction_status="FEASIBLE", post_induction_status="INFEASIBLE",
        )
        d = rec.as_dict() if hasattr(rec, "as_dict") else None
        if d is None:
            import dataclasses
            d = dataclasses.asdict(rec)
        for key, want in (
            ("induction_method", "capacity_tighten"), ("induction_beta", 0.9),
            ("induction_seed", 0), ("pre_induction_status", "FEASIBLE"),
            ("post_induction_status", "INFEASIBLE"),
        ):
            assert d[key] == want, key

    def test_both_sides_of_the_induction_are_representable(self):
        """A row must never be readable as plain 'ITC-2019 infeasible'."""
        from experiments.record import ExperimentRecord
        names = ExperimentRecord.field_names()
        for f in ("induction_beta", "pre_induction_status",
                  "post_induction_status", "induction_method"):
            assert f in names, f


class TestAmendmentDiagnosisGranularity:
    def test_primary_is_two_level_and_the_control_is_course(self):
        assert _load_cfg("benchmark_itc2019_repair_two_level.yaml").granularities \
            == ["two_level"]
        assert _load_cfg("benchmark_itc2019_repair_course_control.yaml").granularities \
            == ["course"]

    def test_course_level_remains_available(self):
        from equitab_solver import strategies
        assert strategies.Granularity("course")
        assert strategies.Granularity("two_level")
        assert strategies.Granularity("student")

    def test_two_level_cannot_silently_look_like_course_level(self):
        """level 1 of two-level IS course granularity, so a record must say
        whether level 2 ran."""
        from experiments.record import ExperimentRecord
        assert "diagnosis_level2_reached" in ExperimentRecord.field_names()
        assert "core_size" in ExperimentRecord.field_names()

    def test_the_two_experiments_are_separate_configs(self):
        a = _load_cfg("benchmark_itc2019_repair_two_level.yaml")
        b = _load_cfg("benchmark_itc2019_repair_course_control.yaml")
        assert a.name != b.name
        # identical in every respect except granularity
        assert [s.label for s in a.instances] == [s.label for s in b.instances]
        assert a.methods == b.methods and a.lambdas == b.lambdas
        assert a.overlap_encoding == b.overlap_encoding == "hybrid"
        assert a.budgets.solve_time_limit_seconds == b.budgets.solve_time_limit_seconds


class TestAmendmentKeepsFrozenPolicy:
    def test_resource_limits_are_unchanged_by_the_amendment(self):
        for name in ("benchmark_itc2019_repair_two_level.yaml",
                     "benchmark_itc2019_repair_course_control.yaml",
                     "benchmark_itc2019_timetable_only.yaml"):
            b = _load_cfg(name).budgets
            assert b.solve_time_limit_seconds == 60
            assert b.call_time_limit_seconds == 30
            assert b.construction_time_limit_seconds == 600
            assert b.diagnosis_budget_seconds == 900
            assert b.repair_budget_seconds == 600
            assert b.max_candidates == 5
            assert b.duplicate_patience == 3

    def test_every_pre_registered_config_uses_the_hybrid_encoding(self):
        for name in ("benchmark_itc2019_repair_two_level.yaml",
                     "benchmark_itc2019_repair_course_control.yaml",
                     "benchmark_itc2019_timetable_only.yaml"):
            assert _load_cfg(name).overlap_encoding == "hybrid"

    def test_repeats_stay_at_one(self):
        for name in ("benchmark_itc2019_repair_two_level.yaml",
                     "benchmark_itc2019_repair_course_control.yaml",
                     "benchmark_itc2019_timetable_only.yaml"):
            assert _load_cfg(name).repeats == 1


class TestPilotRecordsUntouched:
    PILOT = (
        "20261008T1800Z__batch1_itc2019_smoke__b1smoke000001.jsonl",
        "20261008T1810Z__batch1_itc2019_smoke__b1smoke000002.jsonl",
    )
    SHA = {
        "20261008T1800Z__batch1_itc2019_smoke__b1smoke000001.jsonl":
            "52450633c12579719a790731388cf8f31c6877eb6a2a0f284e840745bbc5a31f",
        "20261008T1810Z__batch1_itc2019_smoke__b1smoke000002.jsonl":
            "500b344429b87414da63c835d757e75ed45ad8a65fcc39de97ecf3940131df25",
    }

    def _path(self, name):
        root = _os.path.dirname(_os.path.dirname(
            _os.path.dirname(_os.path.abspath(__file__))))
        return _os.path.join(root, "results", "raw", name)

    def test_the_two_pilot_files_still_exist(self):
        for name in self.PILOT:
            assert _os.path.exists(self._path(name)), name

    def test_their_bytes_are_unchanged(self):
        """The pilot is a permanent record. If this fails, something rewrote
        history."""
        import hashlib
        for name in self.PILOT:
            with open(self._path(name), "rb") as fh:
                got = hashlib.sha256(fh.read()).hexdigest()
            assert got == self.SHA[name], (name, got)

    def test_the_pilot_experiment_ids_are_distinct_and_preserved(self):
        import json
        ids = set()
        for name in self.PILOT:
            with open(self._path(name), encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        ids.add(json.loads(line)["experiment_id"])
        assert ids == {"b1smoke000001", "b1smoke000002"}, ids
