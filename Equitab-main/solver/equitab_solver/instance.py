"""
Instance data model for joint course timetabling and student sectioning.

Follows the ITC-2019 problem definition as described in:
  Rappos, Thiemard, Robert & Heche, "A mixed-integer programming approach for
  solving university course timetabling problems", Journal of Scheduling, 2022.
  (Sections 2 and 3.2, constraints C1-C8.)

NOTE ON THE XML SCHEMA
----------------------
Validated against all 36 official ITC-2019 instance files on 2026-10-07: every
file is well-formed, parses through `parse_xml`, and produced no schema
mismatch. A path-level audit of those files found exactly one attribute present
in the data and not read here, `class/@room`; across all 36 files every class
declaring `room="false"` carries no <room> children and every class with no
<room> children declares it, so `Klass.needs_room` is equivalent to that
attribute on all official data.

`parse_xml` remains deliberately tolerant and `validate_parse` still reports
what it actually found, because an instance from another source may differ.

NOTE ON THE XML PROLOG
----------------------
The official files begin with a UTF-8 BOM and the ITC-2019 DOCTYPE:

    \ufeff<?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE problem PUBLIC "-//ITC 2019//DTD Problem Format/EN" "...dtd">

`assert_prolog_safe` accepts that and still refuses the thing that is actually
dangerous. See its docstring for the measurements behind that distinction.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple


# --------------------------------------------------------------------------
# Core objects
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class TimeAssignment:
    """One admissible time pattern for a class.

    days  : bitmask string over nrDays, e.g. '1010100' = Mon/Wed/Fri
    start : start slot index within the day
    length: number of slots
    weeks : bitmask string over nrWeeks
    penalty: soft cost of choosing this pattern
    """
    days: str
    start: int
    length: int
    weeks: str
    penalty: int = 0

    @property
    def end(self) -> int:
        return self.start + self.length

    def overlaps(self, other: "TimeAssignment") -> bool:
        """Two patterns clash iff they share a week, share a day, and their
        slot intervals intersect. All three must hold."""
        if not _mask_intersect(self.weeks, other.weeks):
            return False
        if not _mask_intersect(self.days, other.days):
            return False
        return self.start < other.end and other.start < self.end


@dataclass(frozen=True)
class RoomOption:
    room_id: str
    penalty: int = 0


@dataclass
class Room:
    id: str
    capacity: int
    unavailable: List[TimeAssignment] = field(default_factory=list)
    travel: Dict[str, int] = field(default_factory=dict)

    def is_available_for(self, t: TimeAssignment) -> bool:
        return not any(t.overlaps(u) for u in self.unavailable)


@dataclass
class Klass:
    """A class (a schedulable event), in ITC-2019 terminology."""
    id: str
    limit: int
    times: List[TimeAssignment]
    rooms: List[RoomOption]
    parent: Optional[str] = None
    subpart_id: str = ""
    config_id: str = ""
    course_id: str = ""

    @property
    def needs_room(self) -> bool:
        return len(self.rooms) > 0


@dataclass
class Subpart:
    id: str
    class_ids: List[str]


@dataclass
class Config:
    id: str
    subparts: List[Subpart]


@dataclass
class Course:
    id: str
    configs: List[Config]


@dataclass
class Distribution:
    type: str
    required: bool
    class_ids: List[str]
    penalty: int = 0


@dataclass
class Student:
    id: str
    course_ids: List[str]


@dataclass
class Instance:
    name: str
    nr_days: int
    nr_weeks: int
    slots_per_day: int
    weight_time: int
    weight_room: int
    weight_distribution: int
    weight_student: int

    rooms: Dict[str, Room]
    classes: Dict[str, Klass]
    courses: Dict[str, Course]
    distributions: List[Distribution]
    students: Dict[str, Student]

    # ---- derived structures -------------------------------------------

    def eligible_classes(self, student_id: str) -> Set[str]:
        """C_s: every class belonging to any configuration of any course the
        student requested. Restricting student variables to this set is what
        keeps the model tractable (Section III-A of the paper)."""
        out: Set[str] = set()
        for course_id in self.students[student_id].course_ids:
            course = self.courses.get(course_id)
            if course is None:
                continue
            for cfg in course.configs:
                for sp in cfg.subparts:
                    out.update(sp.class_ids)
        return out

    def conflict_pairs(self) -> Set[Tuple[str, str]]:
        """P: unordered class pairs co-eligible for at least one student.

        Only these pairs can ever produce a student clash, so only these need
        clash constraints. Generating over all class pairs instead would be
        quadratic in |C| and is the difference between a solvable and an
        unsolvable model."""
        pairs: Set[Tuple[str, str]] = set()
        for sid in self.students:
            elig = sorted(self.eligible_classes(sid))
            for i in range(len(elig)):
                for j in range(i + 1, len(elig)):
                    pairs.add((elig[i], elig[j]))
        return pairs

    def students_of(self, class_id: str) -> List[str]:
        return [s for s in self.students if class_id in self.eligible_classes(s)]

    def summary(self) -> Dict[str, int]:
        return {
            "students": len(self.students),
            "courses": len(self.courses),
            "classes": len(self.classes),
            "rooms": len(self.rooms),
            "distributions": len(self.distributions),
            "conflict_pairs": len(self.conflict_pairs()),
            "student_class_vars": sum(
                len(self.eligible_classes(s)) for s in self.students
            ),
        }


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _mask_intersect(a: str, b: str) -> bool:
    """True if two bitmask strings share a set bit."""
    n = min(len(a), len(b))
    return any(a[i] == "1" and b[i] == "1" for i in range(n))


def _int(el: ET.Element, attr: str, default: int = 0) -> int:
    v = el.get(attr)
    if v is None or v == "":
        return default
    try:
        return int(v)
    except ValueError:
        return default


def _bool(el: ET.Element, attr: str, default: bool = False) -> bool:
    v = el.get(attr)
    if v is None:
        return default
    return v.strip().lower() in ("true", "1", "yes")


# --------------------------------------------------------------------------
# XML parsing
# --------------------------------------------------------------------------

def _parse_time(el: ET.Element, nr_days: int, nr_weeks: int) -> TimeAssignment:
    return TimeAssignment(
        days=el.get("days", "1" * nr_days),
        start=_int(el, "start"),
        length=_int(el, "length", 1),
        weeks=el.get("weeks", "1" * nr_weeks),
        penalty=_int(el, "penalty"),
    )


class MalformedInstance(ValueError):
    """Raised when a document cannot be treated as an instance file at all.

    Distinct from the soft warnings of validate_parse: this means the bytes are
    not usable, not that the schema differed.
    """


BOM = "\ufeff"

# The first element start tag. Everything before it is the prolog, and the
# prolog is the only place a DOCTYPE or an ENTITY declaration can legally
# appear, so it is the only region the guard below has to inspect.
_ELEMENT_START = re.compile(r"<[A-Za-z_:]")


def assert_prolog_safe(xml_text: str) -> None:
    """Refuse a prolog that could drive entity expansion. Raise or return None.

    WHAT WAS MEASURED, AND WHY THE GUARD IS SHAPED THIS WAY
    -------------------------------------------------------
    Against stdlib ElementTree (expat), on this exact codebase:

      external DOCTYPE, no internal subset
          parsed; the external DTD is NOT fetched, because ElementTree installs
          no external-entity handler. A reference to an entity that only the
          external DTD could define yields an empty string, not a fetch.
      internal subset declaring entities
          EXPANDED. A 194-byte document with three nested entity levels
          produced a 1000-character attribute value. This is the
          entity-expansion vector, and it is live.

    So the danger is the internal subset, not the DOCTYPE. The guard therefore
    rejects exactly that, and accepts the official ITC-2019 header, which has
    no internal subset. Nothing here enables DTD loading or entity expansion;
    expat's defaults are left alone.

    Rejected:
      * any <!ENTITY ...> declaration
      * any DOCTYPE carrying an internal subset, i.e. <!DOCTYPE ... [ ... ]>
      * more than one DOCTYPE declaration
      * an unterminated DOCTYPE declaration

    Accepted:
      * no DOCTYPE at all
      * a single DOCTYPE with an external identifier and no internal subset

    Each refusal carries its own message so a caller can tell which rule fired.
    """
    match = _ELEMENT_START.search(xml_text)
    prolog = xml_text if match is None else xml_text[: match.start()]
    lowered = prolog.lower()

    if "<!entity" in lowered:
        raise MalformedInstance(
            "ENTITY declarations are not accepted in instance files"
        )

    first = lowered.find("<!doctype")
    if first == -1:
        return
    if lowered.find("<!doctype", first + 1) != -1:
        raise MalformedInstance(
            "more than one DOCTYPE declaration is not accepted in instance files"
        )

    # Walk the declaration honouring quoted literals, so that a '>' or '['
    # inside a public or system identifier is not mistaken for structure.
    quote = ""
    for ch in prolog[first + len("<!doctype"):]:
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "[":
            raise MalformedInstance(
                "a DOCTYPE with an internal subset is not accepted in instance "
                "files, because an internal subset can declare entities"
            )
        elif ch == ">":
            return
    raise MalformedInstance("unterminated DOCTYPE declaration in instance file")


def parse_xml(path: str) -> Instance:
    """Parse an ITC-2019 instance file from disk."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise MalformedInstance(f"not well-formed XML: {exc}") from exc
    return _parse_root(root)


def parse_string(xml_text: str) -> Instance:
    """Parse an instance from text, for uploads that never touch the filesystem.

    A leading UTF-8 BOM is stripped, and the prolog is checked by
    `assert_prolog_safe`: entity declarations and DOCTYPE internal subsets are
    refused, a plain external DOCTYPE such as the official ITC-2019 one is
    accepted. External entity resolution stays disabled; nothing here turns on
    DTD loading or entity expansion.

    Prefer `parse_xml` for a file already on disk: it streams from the path
    instead of holding the whole document as a decoded string, which matters
    for the larger official instances (the biggest is 45 MB).
    """
    if xml_text.startswith(BOM):
        xml_text = xml_text[len(BOM):]
    assert_prolog_safe(xml_text)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise MalformedInstance(f"not well-formed XML: {exc}") from exc
    return _parse_root(root)


def _parse_root(root: ET.Element) -> Instance:
    """Build an Instance from a parsed document root.

    Tolerant by design: missing optional attributes fall back to permissive
    defaults rather than raising, so that a schema mismatch surfaces as a
    warning from validate_parse rather than a stack trace.
    """
    if root.tag != "problem":
        raise MalformedInstance(
            f"root element is <{root.tag}>, expected <problem>"
        )

    nr_days = _int(root, "nrDays", 7)
    nr_weeks = _int(root, "nrWeeks", 1)
    slots_per_day = _int(root, "slotsPerDay", 288)

    opt = root.find("optimization")
    if opt is not None:
        w_time = _int(opt, "time", 1)
        w_room = _int(opt, "room", 1)
        w_dist = _int(opt, "distribution", 1)
        w_stud = _int(opt, "student", 1)
    else:
        w_time = w_room = w_dist = w_stud = 1

    # ---- rooms
    rooms: Dict[str, Room] = {}
    rooms_el = root.find("rooms")
    if rooms_el is not None:
        for r_el in rooms_el.findall("room"):
            rid = r_el.get("id", "")
            room = Room(id=rid, capacity=_int(r_el, "capacity"))
            for u_el in r_el.findall("unavailable"):
                room.unavailable.append(_parse_time(u_el, nr_days, nr_weeks))
            for t_el in r_el.findall("travel"):
                room.travel[t_el.get("room", "")] = _int(t_el, "value")
            rooms[rid] = room

    # ---- courses / configs / subparts / classes
    classes: Dict[str, Klass] = {}
    courses: Dict[str, Course] = {}
    courses_el = root.find("courses")
    if courses_el is not None:
        for c_el in courses_el.findall("course"):
            course_id = c_el.get("id", "")
            configs: List[Config] = []
            for f_el in c_el.findall("config"):
                config_id = f_el.get("id", "")
                subparts: List[Subpart] = []
                for sp_el in f_el.findall("subpart"):
                    subpart_id = sp_el.get("id", "")
                    class_ids: List[str] = []
                    for k_el in sp_el.findall("class"):
                        kid = k_el.get("id", "")
                        times = [
                            _parse_time(t, nr_days, nr_weeks)
                            for t in k_el.findall("time")
                        ]
                        room_opts = [
                            RoomOption(room_id=r.get("id", ""),
                                       penalty=_int(r, "penalty"))
                            for r in k_el.findall("room")
                        ]
                        classes[kid] = Klass(
                            id=kid,
                            limit=_int(k_el, "limit", 10**9),
                            times=times,
                            rooms=room_opts,
                            parent=k_el.get("parent"),
                            subpart_id=subpart_id,
                            config_id=config_id,
                            course_id=course_id,
                        )
                        class_ids.append(kid)
                    subparts.append(Subpart(id=subpart_id, class_ids=class_ids))
                configs.append(Config(id=config_id, subparts=subparts))
            courses[course_id] = Course(id=course_id, configs=configs)

    # ---- distributions
    distributions: List[Distribution] = []
    d_root = root.find("distributions")
    if d_root is not None:
        for d_el in d_root.findall("distribution"):
            distributions.append(
                Distribution(
                    type=d_el.get("type", ""),
                    required=_bool(d_el, "required", False),
                    class_ids=[c.get("id", "") for c in d_el.findall("class")],
                    penalty=_int(d_el, "penalty"),
                )
            )

    # ---- students
    students: Dict[str, Student] = {}
    s_root = root.find("students")
    if s_root is not None:
        for s_el in s_root.findall("student"):
            sid = s_el.get("id", "")
            students[sid] = Student(
                id=sid,
                course_ids=[c.get("id", "") for c in s_el.findall("course")],
            )

    return Instance(
        name=root.get("name", "unnamed"),
        nr_days=nr_days,
        nr_weeks=nr_weeks,
        slots_per_day=slots_per_day,
        weight_time=w_time,
        weight_room=w_room,
        weight_distribution=w_dist,
        weight_student=w_stud,
        rooms=rooms,
        classes=classes,
        courses=courses,
        distributions=distributions,
        students=students,
    )


def validate_parse(inst: Instance) -> List[str]:
    """Report anything that suggests the file was not understood.

    Run this on the first real ITC-2019 instance. An empty list means the
    schema assumptions held; anything else names the specific mismatch.
    """
    problems: List[str] = []

    if not inst.classes:
        problems.append("no classes parsed - check <courses>/<config>/<subpart>/<class> nesting")
    if not inst.rooms:
        problems.append("no rooms parsed - check <rooms>/<room>")
    if not inst.students:
        problems.append("no students parsed - check <students>/<student>")

    no_time = [c.id for c in inst.classes.values() if not c.times]
    if no_time:
        problems.append(
            f"{len(no_time)} classes have no <time> options (e.g. {no_time[:5]}) "
            "- check the time element name/attributes"
        )

    unlimited = [c.id for c in inst.classes.values() if c.limit >= 10**9]
    if unlimited:
        problems.append(
            f"{len(unlimited)} classes have no 'limit' attribute (e.g. {unlimited[:5]}) "
            "- capacity relaxation will be meaningless for these"
        )

    dangling_rooms = {
        ro.room_id
        for c in inst.classes.values()
        for ro in c.rooms
        if ro.room_id not in inst.rooms
    }
    if dangling_rooms:
        problems.append(f"class room options reference unknown rooms: {sorted(dangling_rooms)[:5]}")

    dangling_courses = {
        cid
        for s in inst.students.values()
        for cid in s.course_ids
        if cid not in inst.courses
    }
    if dangling_courses:
        problems.append(f"students request unknown courses: {sorted(dangling_courses)[:5]}")

    orphan_parents = {
        c.parent
        for c in inst.classes.values()
        if c.parent and c.parent not in inst.classes
    }
    if orphan_parents:
        problems.append(f"classes name unknown parents: {sorted(orphan_parents)[:5]}")

    return problems
