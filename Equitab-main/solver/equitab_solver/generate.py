"""
Synthetic instance generator, emitting the same XML dialect the parser reads.

Purpose is twofold:
  1. Exercise the whole pipeline before the real ITC-2019 files are available.
  2. Provide small, size-controlled instances for the diagnosis latency study,
     which the real instances (hundreds to thousands of classes) cannot give us.

These are NOT a substitute for the benchmark. Any result obtained here is a
development check, not an experimental finding.
"""

from __future__ import annotations

import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from xml.dom import minidom


@dataclass
class GenConfig:
    name: str = "synthetic"
    n_courses: int = 6
    sections_per_course: int = 2
    subparts_per_config: int = 1
    n_students: int = 40
    courses_per_student: int = 3
    n_rooms: int = 4
    room_capacity: int = 25
    class_limit: int = 25
    n_periods: int = 6           # distinct start slots offered per class
    n_days: int = 5
    n_weeks: int = 1
    slots_per_day: int = 288
    slot_length: int = 12        # one hour at 5-minute slots
    seed: int = 0


def generate(cfg: GenConfig) -> ET.Element:
    rng = random.Random(cfg.seed)

    root = ET.Element(
        "problem",
        name=cfg.name,
        nrDays=str(cfg.n_days),
        nrWeeks=str(cfg.n_weeks),
        slotsPerDay=str(cfg.slots_per_day),
    )
    ET.SubElement(
        root, "optimization", time="1", room="1", distribution="1", student="1"
    )

    # ---- rooms
    rooms_el = ET.SubElement(root, "rooms")
    room_ids = []
    for r in range(cfg.n_rooms):
        rid = f"R{r+1}"
        room_ids.append(rid)
        ET.SubElement(rooms_el, "room", id=rid, capacity=str(cfg.room_capacity))

    # ---- candidate time patterns: one per (day, period) combination
    patterns = []
    for d in range(cfg.n_days):
        days_mask = "".join("1" if i == d else "0" for i in range(cfg.n_days))
        for p in range(cfg.n_periods):
            start = 90 + p * cfg.slot_length     # from 07:30 onward
            patterns.append((days_mask, start))

    weeks_mask = "1" * cfg.n_weeks

    # ---- courses / configs / subparts / classes
    courses_el = ET.SubElement(root, "courses")
    course_ids = []
    for c in range(cfg.n_courses):
        cid = f"C{c+1}"
        course_ids.append(cid)
        course_el = ET.SubElement(courses_el, "course", id=cid)
        config_el = ET.SubElement(course_el, "config", id=f"{cid}_F1")
        for sp in range(cfg.subparts_per_config):
            sub_el = ET.SubElement(config_el, "subpart", id=f"{cid}_P{sp+1}")
            for k in range(cfg.sections_per_course):
                kid = f"{cid}_P{sp+1}_S{k+1}"
                class_el = ET.SubElement(
                    sub_el, "class", id=kid, limit=str(cfg.class_limit)
                )
                # each class may use any room, at a small random penalty
                for rid in room_ids:
                    ET.SubElement(
                        class_el, "room", id=rid, penalty=str(rng.randint(0, 2))
                    )
                # each class gets a random subset of patterns
                chosen = rng.sample(patterns, k=min(cfg.n_periods, len(patterns)))
                for days_mask, start in chosen:
                    ET.SubElement(
                        class_el,
                        "time",
                        days=days_mask,
                        start=str(start),
                        length=str(cfg.slot_length),
                        weeks=weeks_mask,
                        penalty=str(rng.randint(0, 3)),
                    )

    # ---- distributions (kept empty by default; the coupling alone is enough
    #      to generate conflicts, and distribution constraints would confound
    #      the diagnosis study)
    ET.SubElement(root, "distributions")

    # ---- students
    students_el = ET.SubElement(root, "students")
    for s in range(cfg.n_students):
        sid = f"S{s+1}"
        s_el = ET.SubElement(students_el, "student", id=sid)
        wanted = rng.sample(course_ids, k=min(cfg.courses_per_student, len(course_ids)))
        for cid in wanted:
            ET.SubElement(s_el, "course", id=cid)

    return root


def write(root: ET.Element, path: str) -> None:
    raw = ET.tostring(root, encoding="unicode")
    pretty = minidom.parseString(raw).toprettyxml(indent="  ")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(pretty)


if __name__ == "__main__":
    import sys

    out = sys.argv[1] if len(sys.argv) > 1 else "data/synthetic_small.xml"
    write(generate(GenConfig()), out)
    print(f"wrote {out}")
