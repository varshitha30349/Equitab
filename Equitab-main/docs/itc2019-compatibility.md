# ITC-2019 official files: compatibility and validation

What the official competition files look like, what EQUITAB does and does not
do with them, and what was measured on 2026-10-07. This is a compatibility and
validation record. **No experiment has been run on these instances yet, and no
result is reported here.**

## The prolog: BOM and DOCTYPE

Every one of the 36 official files opens like this:

```
﻿<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE problem PUBLIC "-//ITC 2019//DTD Problem Format/EN" "http://www.itc2019.org/itc2019.dtd">
```

A UTF-8 byte-order mark, then the competition's DOCTYPE. `parse_string`
previously refused any document containing `<!doctype` or `<!entity`, so it
rejected **all 36** official files, and with them the API upload route and the
benchmark loader.

`parse_string` now strips a single leading BOM and delegates to
`assert_prolog_safe`, which draws the line where the actual danger is.

### Why the line moved to the internal subset

Measured against stdlib ElementTree (expat) in this codebase:

| prolog | result |
|---|---|
| external DOCTYPE, no internal subset | parses; the external DTD is **not fetched**. A reference to an entity only the external DTD could define yields `''`, not a fetch. |
| internal subset declaring entities | **expands.** A 194-byte document with three nested entity levels produced a 1000-character attribute value. |

The entity-expansion vector is the internal subset, not the DOCTYPE. So the
guard refuses the subset and accepts the official header.

### Exact security behaviour

Refused, each with its own message:

* any `<!ENTITY ...>` declaration
* any DOCTYPE carrying an internal subset — `<!DOCTYPE ... [ ... ]>`, including
  an empty `[]`
* more than one DOCTYPE declaration
* an unterminated DOCTYPE declaration

Accepted:

* no DOCTYPE at all
* exactly one DOCTYPE with an external identifier and no internal subset

Unchanged: no DTD loading or entity expansion is enabled anywhere; expat's
defaults are left alone, and external entity resolution stays off. The scanner
walks the declaration honouring quoted literals, so a `>` or `[` inside a
public or system identifier is not mistaken for structure. The guard inspects
only the prolog — everything before the first element start tag — because that
is the only place a DOCTYPE or entity declaration can legally appear.

Twelve regression tests pin this in `solver/tests/test_pipeline.py`
(`TestXmlPrologSecurity`), including an expansion bomb and the case-insensitive
spelling.

## Benchmark loading goes through `parse_xml(path)`

`experiments.instances.load_benchmark` reads from the path with the solver's
`parse_xml` rather than decoding the whole document into a string and calling
`parse_string`. The largest official instance is 45 MB and nothing downstream
needs the text, so holding it was pure cost. The sha256 fingerprint is streamed
in 1 MiB chunks for the same reason.

Routing through the file path does not lose the guard: `load_benchmark` reads
the first 64 KiB, strips a BOM and calls `assert_prolog_safe` on it before
parsing. No parsing logic is duplicated — both the guard and the parser are the
solver's.

`parse_xml` itself is unchanged, and applies no prolog guard of its own. It is
the trusted on-disk path; the guard on the benchmark route is applied by the
caller.

## Schema coverage

All 36 files are well-formed and parse with **no schema mismatch**. A
path-level audit of every element and attribute in the official data found
exactly one attribute present in the files and not read by the parser:
`class/@room`.

It takes only the value `"false"`, on 4,724 classes. Across all 36 files, every
class declaring `room="false"` carries zero `<room>` children, and no class
with zero `<room>` children omits the declaration —
`classes_needing_room + classes_room_false == classes` exactly, in every file.
So `Klass.needs_room`, derived from `len(rooms) > 0`, is equivalent to that
attribute on all official data. Nothing was changed for it; it is recorded as a
known non-read attribute.

## Eight instances contain no students

Eight official files carry `<students></students>` with **zero** `<student>`
elements. Verified against the raw XML independently of the parser: the files
genuinely have no student body.

```
bet-sum18   iku-fal17   iku-spr18   lums-fal17
lums-spr18  lums-sum17  tg-fal17    tg-spr18
```

`validate_parse` reports `no students parsed` for these. **That is not a schema
mismatch**, so `load_benchmark` no longer refuses them: the warning is recorded
in `parse_warnings` and the instance carries a note. Every other warning still
refuses the file.

What they are and are not:

* **valid timetable-only benchmark inputs.** They load, and the timetabling
  side of the model — class limits, room capacity, room availability, time and
  room penalties — applies to them normally.
* **not usable for per-student repair incidence.** With no student body there
  is nothing to attribute a repair to; `equity.evaluate` has no population to
  aggregate over. The proposed MCS + OWA method does not apply to them, and the
  note on the loaded instance says so.

**28 instances carry students** and are the ones available for the full
incidence and equity analysis.

## What EQUITAB does not enforce

Parsed and stored, never enforced in the CP-SAT model:

| Feature | In the official data |
|---|---|
| Distribution constraints (19 types) | **56,667** instances — 42,971 required, 13,696 soft |
| Room travel times | 442,766 entries |
| `weight_distribution` | 2–30 across the files |
| `weight_student` | 0–100; four files set it to 0 |

`model.py` contains zero references to `distribution` or `travel`, and its
objective uses only `weight_time` and `weight_room`.

**Therefore: no unrestricted ITC-2019 feasibility claim is made.** A solution
EQUITAB calls feasible satisfies the constraints EQUITAB models — the four
relaxable families, student clash, and the structural constraints C1–C4 — and
may violate ITC-2019 distribution constraints, including required ones. Any
statement about these instances must be scoped to the families this model
enforces. Every benchmark instance loaded through `load_benchmark` carries a
note saying this, so the qualification travels with the data rather than
living only in a document.

## Load validation, all 36 through `experiments.instances.provision()`

2 vCPU, 3.9 GB RAM, Python 3.10.12, OR-Tools 9.15.6755. `parse s` and
`summary s` are timed separately for attribution; `load s` is the real
`provision()` call. SHA-256 for every file is in the delivered CSV.

| Instance | Load | MB | parse s | summary s | load s | Courses | Classes | Rooms | Students | Distrib. | Conflict pairs | Student equity | Warnings |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `agh-fal17` | ok | 45.0 | 2.69 | 0.82 | 3.57 | 1,363 | 5,081 | 327 | 6,925 | 7,158 | 129,653 | yes | — |
| `agh-fis-spr17` | ok | 15.3 | 0.83 | 0.13 | 0.99 | 340 | 1,239 | 80 | 1,641 | 1,223 | 22,802 | yes | — |
| `agh-ggis-spr17` | ok | 6.1 | 0.31 | 0.36 | 0.74 | 272 | 1,852 | 44 | 2,116 | 2,690 | 69,577 | yes | — |
| `agh-ggos-spr17` | ok | 11.7 | 0.59 | 0.08 | 0.75 | 406 | 1,144 | 84 | 2,254 | 1,689 | 15,783 | yes | — |
| `agh-h-spr17` | ok | 11.3 | 0.56 | 0.02 | 0.66 | 234 | 460 | 39 | 1,988 | 399 | 8,566 | yes | — |
| `bet-fal17` | ok | 4.1 | 0.24 | 0.18 | 0.44 | 353 | 983 | 62 | 3,018 | 1,251 | 88,837 | yes | — |
| `bet-spr18` | ok | 4.4 | 0.23 | 0.28 | 0.57 | 357 | 1,083 | 63 | 2,921 | 1,418 | 126,277 | yes | — |
| `bet-sum18` | ok | 0.1 | 0.01 | 0.0 | 0.03 | 48 | 127 | 46 | 0 | 144 | 0 | **no** | no students |
| `iku-fal17` | ok | 13.2 | 0.99 | 0.0 | 0.89 | 1,206 | 2,641 | 214 | 0 | 2,903 | 0 | **no** | no students |
| `iku-spr18` | ok | 12.9 | 0.89 | 0.0 | 0.86 | 1,290 | 2,782 | 208 | 0 | 3,488 | 0 | **no** | no students |
| `lums-fal17` | ok | 3.3 | 0.14 | 0.0 | 0.16 | 328 | 502 | 97 | 0 | 599 | 0 | **no** | no students |
| `lums-spr18` | ok | 3.2 | 0.13 | 0.0 | 0.16 | 313 | 487 | 73 | 0 | 518 | 0 | **no** | no students |
| `lums-sum17` | ok | 0.2 | 0.01 | 0.0 | 0.03 | 19 | 20 | 62 | 0 | 2 | 0 | **no** | no students |
| `mary-fal18` | ok | 2.6 | 0.13 | 0.15 | 0.32 | 540 | 951 | 93 | 5,051 | 515 | 83,216 | yes | — |
| `mary-spr17` | ok | 3.1 | 0.15 | 0.04 | 0.24 | 544 | 882 | 90 | 3,666 | 3,951 | 25,583 | yes | — |
| `muni-fi-fal17` | ok | 1.4 | 0.07 | 0.28 | 0.36 | 188 | 535 | 36 | 1,685 | 798 | 78,192 | yes | — |
| `muni-fi-spr16` | ok | 1.5 | 0.06 | 0.18 | 0.3 | 228 | 575 | 35 | 1,543 | 740 | 74,826 | yes | — |
| `muni-fi-spr17` | ok | 1.5 | 0.06 | 0.22 | 0.3 | 186 | 516 | 35 | 1,469 | 710 | 82,079 | yes | — |
| `muni-fsps-spr17` | ok | 1.5 | 0.05 | 0.03 | 0.11 | 226 | 561 | 44 | 865 | 400 | 6,934 | yes | — |
| `muni-fsps-spr17c` | ok | 8.1 | 0.39 | 0.04 | 0.48 | 116 | 650 | 29 | 395 | 709 | 19,555 | yes | — |
| `muni-fspsx-fal17` | ok | 12.1 | 0.7 | 0.08 | 0.76 | 515 | 1,623 | 33 | 1,152 | 1,361 | 34,770 | yes | — |
| `muni-pdf-spr16` | ok | 7.0 | 0.4 | 0.22 | 0.69 | 881 | 1,515 | 83 | 3,443 | 1,012 | 86,656 | yes | — |
| `muni-pdf-spr16c` | ok | 16.7 | 0.95 | 0.17 | 1.32 | 1,089 | 2,526 | 70 | 2,938 | 2,028 | 100,922 | yes | — |
| `muni-pdfx-fal17` | ok | 28.6 | 2.04 | 0.74 | 2.64 | 1,635 | 3,717 | 86 | 5,651 | 3,501 | 239,984 | yes | — |
| `nbi-spr18` | ok | 3.7 | 0.17 | 0.03 | 0.24 | 404 | 782 | 67 | 2,293 | 596 | 6,306 | yes | — |
| `pu-c8-spr07` | ok | 9.0 | 0.66 | 1.37 | 2.27 | 1,035 | 2,417 | 213 | 29,514 | 2,004 | 475,576 | yes | — |
| `pu-cs-fal07` | ok | 0.5 | 0.04 | 0.03 | 0.07 | 44 | 174 | 13 | 2,002 | 102 | 2,139 | yes | — |
| `pu-d5-spr17` | ok | 3.0 | 0.13 | 1.91 | 1.97 | 212 | 1,061 | 84 | 13,497 | 1,535 | 186,024 | yes | — |
| `pu-d9-fal19` | ok | 11.4 | 0.95 | 4.6 | 5.61 | 1,154 | 2,798 | 224 | 35,213 | 2,756 | 677,331 | yes | — |
| `pu-llr-spr07` | ok | 4.7 | 0.37 | 0.18 | 0.64 | 602 | 802 | 56 | 27,881 | 329 | 53,902 | yes | — |
| `pu-llr-spr17` | ok | 4.9 | 0.4 | 0.32 | 0.78 | 687 | 1,001 | 75 | 27,018 | 645 | 73,646 | yes | — |
| `pu-proj-fal19` | ok | 33.7 | 3.78 | 102.13 | 101.89 | 2,839 | 8,813 | 770 | 38,437 | 7,837 | 7,434,536 | yes | — |
| `tg-fal17` | ok | 2.0 | 0.08 | 0.0 | 0.11 | 36 | 711 | 23 | 0 | 503 | 0 | **no** | no students |
| `tg-spr18` | ok | 1.8 | 0.08 | 0.0 | 0.1 | 44 | 676 | 24 | 0 | 426 | 0 | **no** | no students |
| `wbg-fal10` | ok | 0.5 | 0.02 | 0.0 | 0.05 | 21 | 150 | 7 | 19 | 82 | 9,289 | yes | — |
| `yach-fal17` | ok | 2.1 | 0.09 | 0.04 | 0.15 | 91 | 417 | 33 | 821 | 645 | 10,852 | yes | — |

**36/36 loaded. 28 with students, 8 without. Zero rejections.** Peak process
RSS 938 MB, on `pu-proj-fal19`. 10,223,813 conflict pairs across all 36.

## `summary()` on the largest instance: measured, then deferred

`load_benchmark` used to call `Instance.summary()`, which calls
`conflict_pairs()` — quadratic in the number of classes **per student**, not in
the number of classes overall. On `pu-proj-fal19` that dominated the load:

```
parse_xml                   3.78 s   548 MB RSS
eligible_classes, all       1.05 s   3,196,991 student-class variables
  |C_s|: mean 83.2, median 32, max 764
  sum of |C_s| choose 2  =  427,323,351 candidate pair insertions
conflict_pairs            101.08 s   7,434,536 distinct pairs, 932 MB RSS
provision() end to end     99.72 s
```

So 99% of a 100-second load was one call the loader made only to fill a
reporting dictionary — and `JointModel` computes the pairs itself when it
builds a model, so doing it at load was duplication.

`ProvisionedInstance.summary` is now a **cached property** rather than a field.
Same seven keys, same values, same type, and every caller is unchanged; it is
simply computed on first access instead of at provisioning time, and
`compute_summary()` forces it explicitly for a caller that wants to be clear
about paying. `induce()` invalidates the cache rather than recomputing, which
also removed a second full computation that every induced benchmark instance
used to pay. `Instance.summary()` itself was not touched.

Measured before and after, provisioning only, fresh process per instance:

| Instance | before | after |
|---|---|---|
| `wbg-fal10` | 0.04 s | 0.05 s |
| `agh-fal17` | 4.66 s | 3.16 s |
| `pu-d9-fal19` | 7.06 s | 1.07 s |
| `pu-proj-fal19` | **99.72 s** | **2.62 s** |
| all 36, total | 131.25 s | 22.44 s |

Peak RSS across all 36 fell from 938 MB to 556 MB. The summary values are
identical when forced: on `pu-proj-fal19`, `compute_summary()` returns exactly
the dict recorded before the change, and takes 98 s to do it — the cost did not
disappear, it moved to the point where something actually asks for the number.

The timings in the per-instance table above are the **pre-change** ones, kept
because the `summary s` column is what the change is about. The after-timings
are the table immediately above this paragraph.
