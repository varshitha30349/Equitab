"""
Reproducible instance provisioning.

Two sources, kept rigorously apart:

  synthetic   built by equitab_solver.generate from an explicit GenConfig.
              Size-controlled, deterministic given a seed. These support the
              scale study and the method comparison. They are NOT the
              benchmark and are never labelled as one.

  benchmark   parsed from an actual ITC-2019 XML file supplied by the user.
              `validate_parse` must return no problems; if it does, the
              instance is REFUSED rather than used with a warning, because a
              half-understood file produces numbers that look like benchmark
              results and are not.

Infeasibility is induced, not hoped for. ITC-2019 instances are constructed to
be feasible, so a diagnosis experiment needs a deliberate, recorded,
reproducible perturbation. Both procedures live in
equitab_solver.infeasibility; this module only selects and records them.

Every provisioned instance carries a fingerprint (sha256 over the XML bytes or
over the canonical generator configuration) so a record can be traced back to
the exact input it measured.
"""

from __future__ import annotations

import hashlib
import json
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from equitab_solver import generate as gen
from equitab_solver import infeasibility
from equitab_solver.instance import (
    Instance,
    assert_prolog_safe,
    parse_string,
    parse_xml,
    validate_parse,
)

from .config import InstanceSpec


class InstanceRefused(RuntimeError):
    """Raised when an instance cannot be used honestly.

    Chiefly: a file declared as the ITC-2019 benchmark that the parser did not
    fully understand. Refusing is the point. A partially parsed benchmark
    instance would yield numbers indistinguishable from real benchmark results.
    """


@dataclass
class ProvisionedInstance:
    """A ready-to-solve instance plus everything needed to reproduce it."""

    label: str
    instance: Instance
    source: str                      # synthetic | benchmark_itc2019
    is_benchmark: bool
    fingerprint: str
    generator_config: Optional[Dict[str, Any]] = None
    # Cache for the `summary` property below. Populated on first access, never
    # at provisioning time.
    _summary: Optional[Dict[str, int]] = None
    path: Optional[str] = None
    parse_warnings: List[str] = field(default_factory=list)
    induction_method: str = "none"
    induction_parameter: Optional[float] = None
    induction_seed: int = 0
    induction_description: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    def compute_summary(self) -> Dict[str, int]:
        """Compute Instance.summary() now, and cache it. Idempotent.

        WHY THIS IS NOT DONE AT PROVISIONING TIME
        -----------------------------------------
        `Instance.summary()` calls `conflict_pairs()`, which is quadratic in
        the number of classes PER STUDENT. Measured on the official
        pu-proj-fal19 (38,437 students, 8,813 classes, |C_s| mean 83.2, max
        764): 427,323,351 candidate pair insertions, 7,434,536 distinct pairs,
        101 s of a 102 s load. Every other official instance loads in under
        7 s.

        Loading an instance does not need that number -- it is a reporting
        figure -- and `JointModel` computes the pairs itself when it builds, so
        doing it at load was pure duplication. It is therefore deferred to the
        first caller that actually wants it, which in practice is the runner
        filling `n_conflict_pairs` on a record.

        `Instance.summary()` itself is unchanged: same keys, same values.
        """
        if self._summary is None:
            self._summary = self.instance.summary()
        return self._summary

    @property
    def summary(self) -> Dict[str, int]:
        """The same seven-key dict as before, computed on first access.

        Callers are unchanged. Be aware that on a large official instance the
        first access is expensive for the reason given in `compute_summary`.
        """
        return self.compute_summary()

    def provenance(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "source": self.source,
            "is_benchmark": self.is_benchmark,
            "fingerprint": self.fingerprint,
            "path": self.path,
            "generator_config": self.generator_config,
            "parse_warnings": list(self.parse_warnings),
            "induction_method": self.induction_method,
            "induction_parameter": self.induction_parameter,
            "induction_seed": self.induction_seed,
            "induction_description": self.induction_description,
            "summary": dict(self.summary),
        }


def _fingerprint_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _fingerprint_file(path: str) -> str:
    """sha256 of a file, streamed.

    Streamed rather than read whole because the official instances run to
    45 MB and nothing here needs the bytes afterwards.
    """
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _fingerprint_obj(obj: Dict[str, Any]) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
    return _fingerprint_bytes(canonical)


def build_synthetic(label: str, generator: Dict[str, Any]) -> ProvisionedInstance:
    """Generate an instance from an explicit configuration.

    Unknown generator keys raise: a silently ignored parameter would make the
    recorded configuration disagree with the instance actually measured.
    """
    known = set(gen.GenConfig.__dataclass_fields__)
    unknown = set(generator) - known
    if unknown:
        raise InstanceRefused(
            f"instance '{label}': unknown generator keys {sorted(unknown)}; "
            f"known keys are {sorted(known)}"
        )
    cfg = gen.GenConfig(**{**{"name": label}, **generator})
    root = gen.generate(cfg)
    xml_text = ET.tostring(root, encoding="unicode")
    inst = parse_string(xml_text)
    cfg_dict = {k: getattr(cfg, k) for k in sorted(known)}
    return ProvisionedInstance(
        label=label,
        instance=inst,
        source="synthetic",
        is_benchmark=False,
        fingerprint=_fingerprint_obj(cfg_dict),
        generator_config=cfg_dict,
        parse_warnings=validate_parse(inst),
        notes=[
            "Synthetic instance. Size-controlled and reproducible, but not the "
            "ITC-2019 benchmark; results from it are not benchmark results."
        ],
    )


# validate_parse's "no students" line is NOT a schema mismatch on the official
# data. Eight of the 36 official files carry <students></students> with zero
# <student> elements: the files genuinely have no student body. That was
# verified against the raw XML, independently of the parser. Those instances
# are valid timetable-only benchmark inputs, so they are loaded rather than
# refused; what they cannot support is per-student repair incidence, and the
# note added below says exactly that.
_NO_STUDENTS_WARNING = "no students parsed"


def load_benchmark(label: str, path: str) -> ProvisionedInstance:
    """Parse an actual ITC-2019 file, refusing anything not fully understood.

    Read from disk with `parse_xml`, not by decoding the whole file into a
    string: the largest official instance is 45 MB and nothing here needs the
    text afterwards. The prolog is still checked by the solver's
    `assert_prolog_safe` before parsing, so routing through the file path does
    not lose the entity-expansion guard that the string path applies. Only the
    first 64 KiB is read for that check, which is where a prolog has to be.
    """
    if not os.path.isfile(path):
        raise InstanceRefused(
            f"instance '{label}': no benchmark file at {path!r}. No ITC-2019 "
            f"result may be reported without the actual benchmark file."
        )

    with open(path, "rb") as fh:
        head = fh.read(1 << 16)
    text = head.decode("utf-8", "replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    assert_prolog_safe(text)                       # raises MalformedInstance

    inst = parse_xml(path)
    problems = validate_parse(inst)

    blocking = [p for p in problems if not p.startswith(_NO_STUDENTS_WARNING)]
    if blocking:
        raise InstanceRefused(
            f"instance '{label}': {path} parsed with {len(blocking)} schema "
            f"problem(s), so it cannot be reported as an ITC-2019 result: "
            + "; ".join(blocking[:5])
        )

    notes = [
        "ITC-2019 benchmark instance, parsed with no schema mismatch reported "
        "by validate_parse."
    ]
    if not inst.students:
        notes.append(
            "This official instance contains no students: <students> is "
            "present but empty. It is a valid timetable-only benchmark input, "
            "but it cannot provide per-student repair incidence, so the "
            "equity model has no population to act on and the proposed method "
            "is not applicable to it."
        )
    notes.append(
        "EQUITAB does not enforce ITC-2019 distribution constraints or room "
        "travel times; they are parsed and stored only. No claim of ITC-2019 "
        "feasibility is made for constraints this model does not enforce."
    )

    return ProvisionedInstance(
        label=label,
        instance=inst,
        source="benchmark_itc2019",
        is_benchmark=True,
        fingerprint=_fingerprint_file(path),
        path=path,
        parse_warnings=list(problems),
        notes=notes,
    )


def induce(pi: ProvisionedInstance, spec: InstanceSpec) -> ProvisionedInstance:
    """Apply the configured infeasibility induction, recording what was done."""
    if spec.induction_method == "none":
        pi.induction_method = "none"
        pi.notes.append(
            "No infeasibility induced. If this instance turns out feasible, "
            "there is nothing to diagnose, and that is a result."
        )
        return pi

    if spec.induction_parameter is None:
        raise InstanceRefused(
            f"instance '{spec.label}': {spec.induction_method} requires an "
            f"explicit parameter"
        )

    if spec.induction_method == "capacity_tighten":
        res = infeasibility.capacity_tighten(pi.instance, float(spec.induction_parameter))
    elif spec.induction_method == "demand_broaden":
        res = infeasibility.demand_broaden(
            pi.instance, int(spec.induction_parameter), seed=spec.induction_seed
        )
    else:  # pragma: no cover - config validation blocks this
        raise InstanceRefused(f"unknown induction method {spec.induction_method!r}")

    pi.instance = res.instance
    # The instance was replaced, so any cached summary is stale. Invalidate
    # rather than recompute: nothing here needs it, and recomputing made an
    # induced benchmark instance pay the conflict-pair cost a second time.
    pi._summary = None
    pi.induction_method = spec.induction_method
    pi.induction_parameter = float(res.parameter)
    pi.induction_seed = spec.induction_seed
    pi.induction_description = res.description
    # The fingerprint must cover the perturbation, not only the base instance.
    pi.fingerprint = _fingerprint_obj(
        {
            "base": pi.fingerprint,
            "induction": spec.induction_method,
            "parameter": float(res.parameter),
            "seed": spec.induction_seed,
        }
    )
    return pi


def provision(spec: InstanceSpec, base_dir: Optional[str] = None) -> ProvisionedInstance:
    """Resolve an InstanceSpec into a solvable instance with full provenance."""
    spec.validate()
    if spec.source == "synthetic":
        pi = build_synthetic(spec.label, dict(spec.generator or {}))
    else:
        path = spec.path or ""
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        pi = load_benchmark(spec.label, path)
    return induce(pi, spec)
