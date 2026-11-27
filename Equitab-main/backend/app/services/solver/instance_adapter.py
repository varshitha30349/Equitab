"""
Instance import: parse, validate, persist.

Malformed documents are rejected, never silently accepted. Schema warnings from
validate_parse are stored verbatim on the instance row, because an empty warning
list is the only evidence that the ITC-2019 format assumptions actually held for
a given file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy.orm import Session

from app.db import models
from app.services.solver import SOLVER_ROOT  # noqa: F401 - sets sys.path

from equitab_solver.generate import GenConfig, generate as gen_instance
from equitab_solver.instance import (  # noqa: E402
    Instance as SolverInstance,
    MalformedInstance,
    parse_string,
    validate_parse,
)


class InstanceRejected(ValueError):
    """The upload is not usable as an instance file."""


@dataclass
class ImportResult:
    instance_id: str
    warnings: List[str]
    summary: dict


def parse_and_validate(xml_text: str) -> tuple[SolverInstance, List[str]]:
    """Parse, then validate. Raises InstanceRejected on unusable input."""
    if not xml_text or not xml_text.strip():
        raise InstanceRejected("the uploaded file is empty")
    try:
        inst = parse_string(xml_text)
    except MalformedInstance as exc:
        raise InstanceRejected(str(exc)) from exc

    warnings = validate_parse(inst)

    # A document that parses but contains nothing usable is a rejection, not a
    # warning: there is no instance to run anything against.
    if not inst.classes and not inst.students:
        raise InstanceRejected(
            "no classes and no students were found; this does not look like an "
            "ITC-2019 instance file"
        )
    return inst, warnings


def persist(
    db: Session,
    inst: SolverInstance,
    xml_text: str,
    name: str,
    source: models.InstanceSource,
    warnings: List[str],
    description: Optional[str] = None,
    generator_config: Optional[dict] = None,
) -> models.Instance:
    """Store the instance row, its raw XML, and the normalised contents."""
    summary = inst.summary()

    row = models.Instance(
        name=name,
        source=source,
        description=description,
        raw_xml=xml_text,
        n_students=summary["students"],
        n_courses=summary["courses"],
        n_classes=summary["classes"],
        n_rooms=summary["rooms"],
        n_distributions=summary["distributions"],
        n_conflict_pairs=summary["conflict_pairs"],
        n_student_class_vars=summary["student_class_vars"],
        parse_warnings=warnings,
        generator_config=generator_config,
    )
    db.add(row)
    db.flush()

    iid = row.id

    for rid, room in inst.rooms.items():
        db.add(
            models.InstanceRoom(
                instance_id=iid,
                ref=rid,
                capacity=room.capacity,
                unavailable=[
                    {"days": u.days, "start": u.start, "length": u.length, "weeks": u.weeks}
                    for u in room.unavailable
                ],
            )
        )

    requests_per_course: dict[str, int] = {}
    for student in inst.students.values():
        for cref in student.course_ids:
            requests_per_course[cref] = requests_per_course.get(cref, 0) + 1

    for cref, course in inst.courses.items():
        n_classes = sum(len(sp.class_ids) for cfg in course.configs for sp in cfg.subparts)
        db.add(
            models.InstanceCourse(
                instance_id=iid,
                ref=cref,
                n_configs=len(course.configs),
                n_classes=n_classes,
                n_requests=requests_per_course.get(cref, 0),
            )
        )
        for cfg in course.configs:
            db.add(
                models.InstanceConfig(
                    instance_id=iid, course_ref=cref, ref=cfg.id
                )
            )
            for sp in cfg.subparts:
                db.add(
                    models.InstanceSubpart(
                        instance_id=iid,
                        course_ref=cref,
                        config_ref=cfg.id,
                        ref=sp.id,
                        class_refs=list(sp.class_ids),
                    )
                )

    for kid, k in inst.classes.items():
        db.add(
            models.InstanceClass(
                instance_id=iid,
                ref=kid,
                course_ref=k.course_id,
                config_ref=k.config_id or None,
                subpart_ref=k.subpart_id or None,
                parent_ref=k.parent,
                enrolment_limit=k.limit if k.limit < 10**9 else None,
                needs_room=k.needs_room,
                n_time_options=len(k.times),
                n_room_options=len(k.rooms),
            )
        )
        for idx, t in enumerate(k.times):
            db.add(
                models.InstanceClassTime(
                    instance_id=iid,
                    class_ref=kid,
                    option_index=idx,
                    days=t.days,
                    start=t.start,
                    length=t.length,
                    weeks=t.weeks,
                    penalty=t.penalty,
                )
            )
        for ro in k.rooms:
            db.add(
                models.InstanceClassRoom(
                    instance_id=iid,
                    class_ref=kid,
                    room_ref=ro.room_id,
                    penalty=ro.penalty,
                )
            )

    for sid, student in inst.students.items():
        db.add(
            models.InstanceStudent(
                instance_id=iid,
                ref=sid,
                course_refs=list(student.course_ids),
                n_requests=len(student.course_ids),
            )
        )

    for d in inst.distributions:
        db.add(
            models.InstanceDistribution(
                instance_id=iid,
                type=d.type,
                required=d.required,
                penalty=d.penalty,
                class_refs=list(d.class_ids),
            )
        )

    db.flush()
    return row


def import_xml(
    db: Session,
    xml_text: str,
    name: str,
    source: models.InstanceSource = models.InstanceSource.UPLOAD,
    description: Optional[str] = None,
    generator_config: Optional[dict] = None,
) -> ImportResult:
    inst, warnings = parse_and_validate(xml_text)
    row = persist(
        db, inst, xml_text, name, source, warnings, description, generator_config
    )
    return ImportResult(
        instance_id=row.id, warnings=warnings, summary=inst.summary()
    )


def build_synthetic(params: dict) -> tuple[str, dict]:
    """Generate a synthetic instance and return its XML plus the config used.

    Synthetic instances are development and scaling aids. They are marked as
    such on the instance row and are never reported as experimental findings.
    """
    import xml.etree.ElementTree as ET

    cfg = GenConfig(**params)
    root = gen_instance(cfg)
    return ET.tostring(root, encoding="unicode"), params


def load_solver_instance(row: models.Instance) -> SolverInstance:
    """Rebuild the solver object from the stored XML.

    Always from the raw bytes, never from the normalised tables, so a run is
    reproducible from exactly what was uploaded.
    """
    if not row.raw_xml:
        raise InstanceRejected(
            f"instance {row.id} has no stored XML and cannot be re-solved"
        )
    return parse_string(row.raw_xml)
