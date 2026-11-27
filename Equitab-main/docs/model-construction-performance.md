# Overlap-clause generation: what was optimised, and what was not

An engineering note on `JointModel._link_overlap`. **The formulation is
unchanged.** This records a memoisation of an existing pure predicate and the
reuse of its exact results, nothing more.

## The clause, unchanged

For every class pair the model tracks and every pair of their time options that
overlap:

```
q[c1,c2]  >=  x[c1,t1] + x[c2,t2] - 1          (Equation 12)
```

emitted where, and only where, two time assignments

```
share a week  AND  share a day  AND  their slot intervals intersect
```

Same clause, same literals, same pairs, same emission order.

## The original cost

```
cost  =  Σ over relevant class pairs  |T(c1)| x |T(c2)|
```

walked twice — once over student conflict pairs, once over room-sharing pairs —
with `TimeAssignment.overlaps` called for every combination at a measured
~1.3 µs. Measured on the official instances:

| Instance | Pair combinations | Overlap rate | `_link_overlap` before |
|---|---:|---:|---:|
| `pu-cs-fal07` | 1,641,885 | 5.3% | 2.14 s |
| `wbg-fal10` | 15,112,226 | 4.0% | 18.93 s |
| `muni-fi-spr16` | 40,762,359 | 4.0% | not run |
| `yach-fal17` | 117,574,043 | 5.0% | 166.5 s, unfinished |
| `agh-fis-spr17` | 5,848,014,130 | 2.5% | not run |

95–97% of that work established that two patterns do *not* overlap, and the
same frozen pattern values were re-tested over and over: 20× on
`pu-cs-fal07`, 437× on `yach-fal17`, 491× on `wbg-fal10`.

## What the optimisation does

`TimeAssignment` is a frozen dataclass, so `overlaps` is a pure function of two
values and its result can be reused. Three layers, all private to `model.py`:

1. **Pattern interning.** Each distinct `TimeAssignment` value gets an integer
   id once. A class signature is the tuple of its option ids, in order. Ids are
   in bijection with distinct values, so two classes share a signature only if
   their option lists are equal element for element, in the same order — two
   genuinely different lists can never share a cache entry.
2. **Predicate memo.** `overlaps` is memoised per ordered `(i, j)` id pair in a
   sparse dict keyed on a packed integer. Symmetry is not assumed. A dense
   matrix was tried and rejected: `agh-fis-spr17` has 10,039 distinct patterns,
   and preallocating 10,039² cost 800 MB before a single clause was emitted.
3. **Overlap-index cache.** The list of overlapping `(i1, i2)` option indices
   is cached per pair of signatures, produced with `i1` outer and `i2` inner
   ascending — the order the former nested loops visited. Emission then
   iterates only that list, so the non-overlapping 95–97% leave the loop.

`instance.py` is untouched; `TimeAssignment`'s representation is unchanged.

## Measured effect

| Instance | `_link_overlap` before | after | Total build before | after | Peak RSS before | after |
|---|---:|---:|---:|---:|---:|---:|
| `pu-cs-fal07` | 2.14 s | **0.35 s** | 4.60 s | **2.84 s** | 254 MB | 256 MB |
| `wbg-fal10` | 18.93 s | **1.71 s** | 19.33 s | **2.13 s** | 232 MB | 235 MB |
| `muni-fi-spr16` | not run | **6.86 s** | not run | **31.64 s** | — | 1,295 MB |
| `yach-fal17` | 166.5 s, unfinished | **15.19 s** | >166 s, killed | **21.36 s** | 1,231 MB+ | 1,489 MB |
| `agh-fis-spr17` | not run | call 1 **10.94 s**; call 2 out of memory | — | **fails** | — | — |

Per-combination cost falls from ~1.3 µs to 0.10–0.26 µs. Clause counts,
variable counts and relaxable-family counts are **identical** before and after
on every instance that builds.

## Two limitations, stated plainly

**This does not change how many clauses the formulation emits.** On
`agh-fis-spr17` the clause count is about 147 million (measured by sampling the
overlap rate over its room-sharing pairs). Under a 3.0 GB cap the build now
completes its first `_link_overlap` call in 10.94 s and then **runs out of
memory** in the second while emitting clauses. That is the formulation's
encoding size, not loop overhead, and no amount of memoisation touches it.
**The largest official instances are not made tractable by this change and no
such claim is made.** `agh-fal17`, with 5,081 classes and 327 rooms, will be
worse again.

**On mid-size instances the bottleneck has moved elsewhere.** On
`muni-fi-spr16`, `_link_overlap` is now 6.86 s of a 31.64 s build; the
remaining 24.58 s is in the per-class × per-student loops (class limit, room
capacity, student clash), which iterate every student for every class or pair.
That is a pre-existing cost, untouched here, and a separate decision.

## Student-clash generation: eligibility indexing

A second implementation optimisation, in the same category as the one above:
memoised/indexed lookup of information already implicit in the data, emitting
the same constraints in the same order.

### The constraint, unchanged

For every student eligible for both classes of a conflict pair:

```
z[s,c1] + z[s,c2] + q[c1,c2]  <=  2
```

Same variables, same unit coefficients, same bound, no enforcement literal, and
`hard_clash` still gates the whole block.

### The original cost

```
O(|conflict_pairs| x |students|)
```

The loop walked **every** student for **every** conflict pair and tested
`(sid, c1) in z and (sid, c2) in z`, discarding almost all of them:

| Instance | Pairs | Students | Candidate iterations | Constraints | Hit rate |
|---|---:|---:|---:|---:|---:|
| `wbg-fal10` | 9,289 | 19 | 176,491 | 45,648 | 25.9% |
| `pu-cs-fal07` | 2,139 | 2,002 | 4,282,278 | 357,741 | 8.4% |
| `yach-fal17` | 10,852 | 821 | 8,909,492 | 586,133 | 6.6% |
| `muni-fi-spr16` | 74,826 | 1,543 | **115,456,518** | 2,065,730 | **1.8%** |

### What the optimisation does

`_student_index()` inverts `self.z` once into `class id -> students`, as both an
ordered list and a membership set. The predicate indexed is membership in
`self.z` — which is what the loop actually tested — not "requests the course",
so the index cannot drift from the condition it replaces. Emission then filters
the **shorter** of the two classes' lists against the other's set.

Complexity becomes `O(Σ over pairs of min(|S(c1)|, |S(c2)|))` instead of
`O(|P| x |S|)`.

**Order is preserved.** `self._elig` is built by comprehension over
`inst.students` and `self.z` is populated from it, so each class's student list
is a *subsequence* of `inst.students`. Filtering either list by the other's set
yields the eligible students in `inst.students` order — the order the former
`for sid in inst.students` loop emitted them in — and a test asserts the two
filtering directions agree.

### Measured effect

| Instance | Candidate iterations | after | eliminated | Clash stage before | after | Build before | after |
|---|---:|---:|---:|---:|---:|---:|---:|
| `wbg-fal10` | 176,491 | 63,280 | 64.2% | 0.339 s | 0.311 s | 2.13 s | **1.93 s** |
| `pu-cs-fal07` | 4,282,278 | 476,717 | 88.9% | 3.706 s | 3.028 s | 2.84 s | **2.41 s** |
| `yach-fal17` | 8,909,492 | 771,149 | 91.3% | 6.119 s | 4.677 s | 21.36 s | **19.75 s** |
| `muni-fi-spr16` | 115,456,518 | **5,933,097** | **94.9%** | 46.031 s | **17.242 s** | 31.64 s | **21.03 s** |

Clash-stage figures are under `line_profiler` and carry its overhead; build
times are unprofiled. Line hits in that stage fell from 237,259,881 to
14,530,538 on `muni-fi-spr16`. Variable, constraint, q, z, and per-family
relaxable counts are **identical** before and after on all four instances, and
the number of `Add` calls in the stage is unchanged.

The residual 17.242 s on `muni-fi-spr16` is the 2,065,730 `Add` calls
themselves — constraint creation the encoding requires, not enumeration
overhead. The wasted scanning is what this removed.

### Limitation

This does nothing for the overlap clause-count wall. `agh-fis-spr17` and
`agh-fal17` remain out of reach for the reason given above, and this change is
not claimed to help them.

## Overlap clauses: exact duplicate elimination

A class pair can appear in both pair sets `_link_overlap` is called with — the
student-conflict set from `inst.conflict_pairs()` and the room-sharing set from
`_room_sharing_pairs()`. Before this change the method was called once per set
and emitted the pair's clauses on each call, so every clause of such a pair was
sent to CP-SAT **twice, identically**.

### What is removed, and what is not

Only **exact duplicate clauses**: same three literals, same polarities, same
`q` variable, same `x` variables. Nothing is removed because two clauses are
merely similar. `_link_overlap` records the class pairs it has already emitted
and skips a pair it has seen; **the first occurrence stays at its original
position** and the later one is skipped. The sequence is not sorted and the
order of the survivors is not otherwise disturbed.

Recording the *pair* rather than each clause identity is sound here, and was
verified mechanically on four official instances before it was implemented:

* `q[c1,c2]` is unique to the pair, so no clause of one pair can equal a clause
  of another;
* `_overlap_indices(c1, c2)` yields each `(i1, i2)` position at most once, so a
  single pass emits no duplicate within itself;
* every duplicate group has size exactly **2** — the size histogram is `{2: N}`
  with no triples, as there are only two passes;
* the duplicate clause count **equals** the pair-level prediction exactly, and
  the number of duplicated clauses whose pair is not in both sets is **0**.

### Why this cannot change the feasible set

* Boolean conjunction is idempotent: `C ∧ C ≡ C`. Dropping a repeat of a clause
  already asserted removes no restriction and adds none.
* **Duplicate overlap clauses carry no enforcement literal.** Counted from the
  proto on all four instances: overlap clauses with a non-empty
  `enforcement_literal` = **0**. They are hard clauses, not assumption-guarded
  ones.
* **They belong to no relaxable family.** No `q` or `x` variable index appears
  among the assumption literals, so no overlap clause — duplicate or not — is
  reachable from `jm.relaxables`, and none can appear in a MUS or an MCS.

The **mathematical feasible set is therefore unchanged**, and so is every
variable count: identical before and after on all four instances.

### What could change, honestly stated

CP-SAT's search path and its choice of unsatisfiable core are not functions of
the feasible set alone; they can depend on the constraint list it is handed. A
different *valid* MUS or MCS could in principle be returned. The controlled
hash-seed study below found **no** such divergence, but that is an observation
on the cases tested, not a theorem, and the regression tests assert MUS/MCS
**validity and minimality**, never identity.

### Measured effect

Both modes run in the same process on the same parsed instance, with the
pre-change body substituted for `_link_overlap`; `PYTHONHASHSEED=0`,
`demand_granularity="course"`. All figures below are **measured**.

| | `wbg-fal10` | | `pu-cs-fal07` | | `muni-fi-spr16` | | `yach-fal17` | |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| | before | after | before | after | before | after | before | after |
| Overlap preprocessing (intern) | 0.002 s | 0.002 s | 0.002 s | 0.002 s | 0.005 s | 0.005 s | 0.008 s | 0.008 s |
| Conflict-overlap stage | 0.989 s | 1.079 s | 0.208 s | 0.182 s | 4.915 s | 5.346 s | 4.471 s | 4.381 s |
| Room-overlap stage | 0.656 s | **0.169 s** | 0.389 s | **0.260 s** | 2.496 s | **1.807 s** | 11.834 s | **9.478 s** |
| Overlap clauses, conflict pass | 350,009 | 350,009 | 34,176 | 34,176 | 956,029 | 956,029 | 1,506,020 | 1,506,020 |
| Overlap clauses, room pass | 250,586 | **41,952** | 53,300 | **36,543** | 660,517 | **361,661** | 4,185,943 | **3,432,800** |
| Overlap clauses, total | 600,595 | **391,961** | 87,476 | **70,719** | 1,616,546 | **1,317,690** | 5,691,963 | **4,938,820** |
| Duplicates removed | — | 208,634 (**34.7%**) | — | 16,757 (**19.2%**) | — | 298,856 (**18.5%**) | — | 753,143 (**13.2%**) |
| Total model construction | 2.00 s | **1.85 s** | 3.82 s | **3.12 s** | 21.31 s | **20.70 s** | 21.87 s | **19.06 s** |
| Peak RSS | 234.6 MB | **195.1 MB** | 262.0 MB | 259.2 MB | 1357.9 MB | 1305.1 MB | 1507.4 MB | **1365.9 MB** |
| Total variables | 16,943 | 16,943 | 46,030 | 46,030 | 183,501 | 183,501 | 95,187 | 95,187 |
| Total constraints | 664,732 | **456,098** | 466,628 | **449,871** | 3,904,055 | **3,605,199** | 6,453,955 | **5,700,812** |

The conflict pass is **not** improved and on two instances was slightly slower
in this single sample (`wbg-fal10` 0.989 → 1.079 s, `muni-fi-spr16` 4.915 →
5.346 s). That is expected: the first pass can contain no duplicates, so it
pays the set insert for every pair and gains nothing. Each figure is one
observation and run-to-run noise is of the same order, so those two numbers are
not reported as a measured regression. The whole saving is in the second pass.

### Diagnosis: controlled hash-seed study

Under `PYTHONHASHSEED` ∈ {0, 1, 2, 7}, on a 12-student and a 40-student
generated instance, both modes in the same process:

| | 12-student | | 40-student | |
|---|---:|---:|---:|---:|
| | before | after | before | after |
| Variables | 126 | 126 | 370 | 370 |
| Constraints | 208 | **203** | 705 | **680** |
| Core size | 15 | 15 | 25 | 25 |
| Core contents identical | — | **yes** | — | **yes** |
| MCS candidates | 1 | 1 | — | — |
| Candidate lists identical | — | **yes** | — | **yes** |

Every MCS was sufficiency-checked by re-solve and minimality-checked by
`verify_minimality`; repair incidence had one entry per student, all values
≥ 0. **This identity is a reported observation of a controlled experiment, not
a general invariant.** The general regression tests assert validity and
minimality only.

### The important negative result: this does not solve the size wall

`agh-fis-spr17` and `agh-fal17` were **not built** — no unrestricted build was
attempted, and neither is claimed to become feasible. A bounded, build-free
census was run instead: no `CpModel` is constructed, only the interning state
and the repository's own unmodified `_intern_patterns`, `_overlaps_by_id`,
`_overlap_indices`, `conflict_pairs()` and `_room_sharing_pairs()`. An exact
full census was still OOM-killed on `agh-fis-spr17`, so the clause figures are
**SAMPLED** (20,000 pairs per set, seed 0) and the totals derived from them are
**ESTIMATES**. Pair counts and the duplicate-pair count are **MEASURED, exact**.

| | `agh-fis-spr17` | `agh-fal17` |
|---|---:|---:|
| Classes / students (measured) | 1,239 / 1,641 | 5,081 / 6,925 |
| Distinct time patterns (measured) | 10,039 | 17,141 |
| Conflict pairs (measured, exact) | 22,802 | 129,653 |
| Room pairs (measured, exact) | 100,732 | 1,669,213 |
| Pairs in both (measured, exact) | 3,249 | 57,057 |
| Mean clauses/pair, conflict (sampled) | 96.53 | 145.19 |
| Mean clauses/pair, room (sampled) | 1,483.28 | 292.78 |
| Mean clauses/pair, duplicated (sampled) | 205.47 | 120.28 |
| Overlap clauses before (**estimated**) | ~151,614,000 | ~507,531,000 |
| Overlap clauses after (**estimated**) | ~150,947,000 | ~500,669,000 |
| Duplicates removed (**estimated**) | ~667,600 — **0.44%** | ~6,862,700 — **1.35%** |

Duplicate elimination therefore does **not** materially move the memory wall on
the two instances that actually fail. The reason is structural: the duplicate
set is the *intersection* of the two pair sets, and on these instances room
pairs outnumber conflict pairs 4.4x and 12.9x, so the intersection is a
vanishing fraction of the room pass. The mid-size instances benefit precisely
because their two pair sets are of comparable size.

A second signal from the same run: on `agh-fis-spr17` the
`_overlap_indices_cache` alone reached 3.59 GB after sampling 20,000 of the
100,732 room pairs, with zero clauses emitted.

**This is an implementation optimisation that removes redundant duplicate
clauses. It is not a new formulation, not a new overlap encoding and not a
relaxation, and the formulation-size problem is not solved: 13-35% on mid-size
instances, under 1.4% on the instances that do not build.**

## An exact alternative: the arithmetic overlap encoding

`JointModel(..., overlap_encoding=...)` selects how `q[c1,c2]` is linked to the
chosen time options. `"pairwise"` is the **default** and the reference
implementation, unchanged. `"arithmetic"` is the Phase 3F decomposition.
`"hybrid"` (per-pair selection) is not implemented yet and raises
`NotImplementedError` rather than falling back silently.

### Why the pairwise encoding scales poorly

One clause per overlapping option combination, so `O(|T_c1| x |T_c2|)` per
pair. Measured on the official instances, `|T_c|` reaches **3,738** on
`agh-fis-spr17` and **1,575** on `agh-fal17`, and a single pair can need
**52,990** clauses. Phase 3B removed the predicate re-evaluation and Phase 3E
removed the duplicate clauses; the `T^2` term is what neither touched.

### The decomposition

Per class with at least one time option, channelled from the one-hot `x`:

    s_c    = sum_t start(t) * x[c,t]                                   (F1)
    e_c    = sum_t end(t)   * x[c,t]                                   (F2)
    D_c[d] = sum_{t : bit(days(t), d)}  x[c,t]                         (F3)
    W_c[w] = sum_{t : bit(weeks(t), w)} x[c,t]                         (F4)

Per pair, with auxiliaries `nsd, nsw, b12, b21`:

    nsd + D_c1[d] + D_c2[d] <= 2        for each shared day d          (F5)
    nsw + W_c1[w] + W_c2[w] <= 2        for each shared week w         (F6)
    b12 => e_c1 <= s_c2                                                (F7)
    b21 => e_c2 <= s_c1                                                (F8)
    q[c1,c2] OR nsd OR nsw OR b12 OR b21                               (F9)

`bit(mask, i)` is `i < len(mask) and mask[i] == '1'`. Masks are **not padded**:
`_parse_time` stores the attribute verbatim and `_mask_intersect` compares only
`i < min(len(a), len(b))`, so an out-of-range index must count as inactive.
Indexing by `nrDays`, or padding with ones, would diverge.

F7/F8 use native CP-SAT reification (`OnlyEnforceIf` on a linear constraint),
verified on OR-Tools 9.15.6755 to be a one-way implication in both directions
of the test; **no big-M term is introduced**.

### The one-sided `q`, and why that matters

The model contains only `q >= x[c1,t1] + x[c2,t2] - 1` and never `q <= overlap`
— `q` occurs at exactly five sites in the package and none bounds it above. So
`q` is an **upper bound on true overlap**, not an equivalence, and a spuriously
high `q` only ever adds restrictions. F5-F9 are one-sided in the same
direction: nothing forces an auxiliary on, so F9 means `overlap => q`, never
`q <=> overlap`.

### Projection equivalence

C1 asserts `AddExactlyOne` over `x[c,.]`, so F1-F4 make `s, e, D, W` functions
of `x`. For the selected `t1, t2`, `q` is forced to 1 exactly when a day is
shared **and** a week is shared **and** `s2 < e1` **and** `s1 < e2` — which is
`TimeAssignment.overlaps`, conjunct for conjunct. The feasible set projected
onto `(x, y, z, Z, q)` is therefore identical. Three exact short-circuits emit
nothing for a pair whose options can never overlap (no common active day, no
common active week, or always-separated slot ranges); in each case an escape
literal is assertable for every `x`, so F9 could never force `q`, and the
pairwise path emits no clause either.

All auxiliaries are **hard and assumption-free**: none is registered in
`relaxables`, none is an assumption literal, none receives an objective
coefficient. `relaxables`, MUS and MCS semantics, repair incidence and the
equity layer are untouched.

What **can** change is CP-SAT's search path and which of several equally valid
cores it returns.

### Validation

`solver/tests/test_overlap_encoding_equivalence.py`. The specification is
stated independently of the encoder and compared against two further witnesses
— the clauses decoded out of the pairwise proto, and the suite's existing
`reference_overlap` — over every complete `x` assignment of 16 fixtures (65
assignments, 138 pair comparisons). The production arithmetic encoding is then
observed by asking CP-SAT whether `q = 0` survives each fixed `x` in a probe
model holding only `x`, C1, `q` and F1-F9. Fixtures cover identical, adjacent,
contained and disjoint slots, disjoint and partially shared weeks, asymmetric
option sets, zero-length intervals, **unequal day and week mask lengths**, a
class with no time options, and room-only / conflict-only / both-sets pairs.

### Measured construction effect (`PYTHONHASHSEED=0`, course granularity)

Overlap-encoding constraints only, isolated by subtracting the non-overlap base
from each total. These are **implementation-validation measurements**, not
final benchmark results.

| | `wbg-fal10` | `pu-cs-fal07` | `muni-fi-spr16` | `yach-fal17` |
|---|---:|---:|---:|---:|
| pairwise overlap constraints | 391,961 | 70,719 | 1,317,690 | 4,938,820 |
| arithmetic overlap constraints | **231,830** | 87,927 | **1,285,136** | **722,787** |
| ratio | **0.591x** | **1.243x (worse)** | 0.975x | **0.146x** |
| per encoded pair | 23.1 | 20.7 | 16.4 | 20.4 |
| pairs encoded / skipped exactly | 10,031 / 222 | 4,240 / 421 | 78,529 / 16,564 | 35,440 / 5,461 |
| total constraints | 456,098 -> 295,967 | 449,871 -> 467,079 | 3,605,199 -> 3,572,645 | 5,700,812 -> **1,484,779** |
| total variables | 16,943 -> 60,410 | 46,030 -> 66,475 | 183,501 -> 507,046 | 95,187 -> 245,556 |
| build time (s) | 1.50 -> 1.60 | 2.57 -> 2.77 | 23.86 -> **32.25** | 21.40 -> **11.44** |
| peak RSS (MB) | 195.3 -> 201.0 | 259.2 -> 272.6 | 1304.9 -> **1412.0** | 1365.6 -> **658.0** |

`x`, `y`, `z`, `q` and `relaxables` counts are **identical** in both modes on
all four instances. The added variables are the auxiliaries: 1.4x to 3.6x more
variables in total.

**The arithmetic encoding is not uniformly better, and is not claimed to be.**
It is worse on `pu-cs-fal07` (constraints) and on `muni-fi-spr16` (build time
and RSS), roughly neutral on `muni-fi-spr16` constraint count, and clearly
better on `yach-fal17` (6.8x fewer overlap constraints, 1.9x faster build, 2.1x
less memory). That split is what motivates the per-pair hybrid, which is not
implemented yet.

A measured deviation from the Phase 3F estimate, recorded because it matters:
Phase 3F predicted a uniform `|D| + |W| + 3` per pair and therefore a
regression on `muni-fi-spr16`. The implementation emits F5/F6 only over the
indices **both** classes can actually activate and skips structurally hopeless
pairs, giving 16.4-23.1 constraints per pair instead, so the measured
`muni-fi-spr16` constraint count is slightly lower rather than higher. The
measurement supersedes the prediction.

### Not established

Nothing here shows that `agh-fis-spr17` or `agh-fal17` build: neither was
attempted in this phase. The Phase 3F figures for them remain **sampled
estimates and predictions**, not measurements, and the predicted 72x / 24.9x
reductions have **not** been observed. Solve behaviour is also not established:
with a 45 s limit both modes returned `FEASIBLE` on `wbg-fal10` and
`pu-cs-fal07`, but the incumbent objectives differ in opposite directions
(32 vs 237; 592 vs 100), which says only that the search path changed.

## Hybrid exact overlap encoding

`overlap_encoding="hybrid"` chooses, **per pair**, between the two encodings
above. The default is still `"pairwise"`.

### Motivation

MEASURED in Part 4: neither uniform encoding wins everywhere. The pairwise form
costs `O(|T_c1| x |T_c2|)` per pair and is unbeatable on a pair with few or no
overlapping combinations; the arithmetic form costs `O(shared days + shared
weeks)` and is far cheaper on a pair with many. On `agh-fal17` the median pair
needs **zero** pairwise clauses while the heaviest needs **31,455**, so the
right choice is a property of the pair, not of the instance.

### Composition, and why it needs no new proof

There is **no third encoding**. Each pair is handed either to
`_emit_pairwise_pair` (the reference clauses, extracted verbatim so that
`pairwise` and the pairwise half of `hybrid` run the same code) or to
`_arith_link_pair` (the Phase 3F decomposition). The Phase 3F projection
argument is stated per pair and uses no property of any other pair — each pair
owns its `q` and, in the arithmetic case, its own `nsd`, `nsw`, `b12`, `b21` —
so composing the two choices pair by pair preserves the projection onto
`(x, y, z, Z, q)`. **PROVEN**, conditional on the two halves, each of which was
validated independently.

The practical consequence: the selector affects model **size only**. A misjudged
pair costs constraints, never correctness.

### The deterministic selector

Evaluated per pair from values computed before any constraint for that pair:

1–4. **Exact zero cases**, where neither form emits anything: a class with no
time options; no day active in both classes; no week active in both; slot
ranges separated under every selection. Nothing is emitted and the pair is
counted as *skipped*.

5. `arith_cost = |shared days| + |shared weeks| + 3` — exactly what
`_arith_link_pair` emits (F5 per shared day, F6 per shared week, F7, F8, F9).

6. If `|T_c1| x |T_c2| > HYBRID_INDEX_COMBINATION_LIMIT` (100,000), take
arithmetic without estimating further. This is the guard that stops the
selector from inspecting the very index list the arithmetic form exists to
avoid.

7. Otherwise bound the pairwise cost from **above**, cheaply. An overlapping
combination must share a day and share a week, so with `n1(d)` the number of
`c1`'s options active on day `d`:

```
bound = min( |T_c1| x |T_c2| ,
             Σ over shared d of n1(d) x n2(d) ,
             Σ over shared w of w1(w) x w2(w) )
```

Each term counts every genuinely overlapping combination at least once, so the
minimum is an upper bound. It is `O(|shared days| + |shared weeks|)` and
touches no option pair.

8. Choose arithmetic iff `arith_cost < bound`; ties and anything unresolved go
to the reference encoding.

**Determinism.** Every quantity is a function of the pair alone, from sorted
index keys and order-independent sums, so the choice cannot depend on
dictionary iteration order. MEASURED: identical pair split, estimates and
variable/constraint counts on `wbg-fal10` and `pu-cs-fal07` under
`PYTHONHASHSEED` 0, 1, 2 and 7.

**Memory.** `_overlap_indices` is consulted only for a pair whose bound is
already below `arith_cost`, hence at most `|shared days| + |shared weeks| + 3`.
The list such a pair caches is therefore that short, so the pairwise index
cache cannot grow large under this rule.

**It is a size heuristic, not an optimisation.** Step 7 bounds rather than
counts, so the rule can pick the larger of two exact encodings. The one
measured miss is recorded below.

### Measured construction results

`PYTHONHASHSEED=0`, course granularity, one instance+mode per process, all
three modes rebuilt from the same code. Overlap constraints are
`pairwise clauses + arithmetic pair constraints + arithmetic class
channelling`.

| | mode | `wbg-fal10` | `pu-cs-fal07` | `muni-fi-spr16` | `yach-fal17` |
|---|---|---:|---:|---:|---:|
| overlap constraints | pairwise | 391,961 | **70,719** | 1,317,690 | 4,938,820 |
| | arithmetic | 231,830 | 87,927 | 1,285,136 | 722,787 |
| | **hybrid** | **231,782** | 87,927 | **897,097** | **630,459** |
| total constraints | pairwise | 456,098 | **449,871** | 3,605,199 | 5,700,812 |
| | **hybrid** | **295,919** | 467,079 | **3,184,606** | **1,392,451** |
| total variables | pairwise | **16,943** | **46,030** | **183,501** | **95,187** |
| | **hybrid** | 60,398 | 66,475 | 393,839 | 219,756 |
| build time (s) | pairwise | **3.68** | **6.65** | 49.22 | 45.09 |
| | **hybrid** | 3.87 | 7.83 | **48.17** | **21.78** |
| peak RSS (MB) | pairwise | **195.5** | **259.0** | 1305.1 | 1365.6 |
| | **hybrid** | 201.0 | 272.8 | **1275.7** | **625.2** |
| pairs pairwise / arithmetic / skipped | hybrid | 3 / 10,028 / 222 | 0 / 4,240 / 421 | 28,038 / 50,491 / 16,564 | 6,450 / 28,990 / 5,461 |
| estimated vs actual overlap | hybrid | 228,475 / 228,439 | 84,442 / 84,442 | 1,026,612 / 888,723 | 676,434 / 621,850 |

`x`, `y`, `z`, `q` and `relaxables` counts are **identical** in all three modes
on all four instances. The three pair counters partition the distinct pairs
exactly in every run. The estimate is an upper bound on what the selected
halves emitted in every case, as it must be.

Build times in this table are not comparable with the Part 4 table: the
harness instruments more methods and the runs are a fresh matrix. Within the
table they are comparable.

**The one measured miss.** On `pu-cs-fal07` the rule sends every pair to
arithmetic and lands at 87,927 overlap constraints where pairwise needs 70,719
— 24% worse on the overlap term, 3.8% worse on total constraints. The cause is
step 7's looseness: `arith_cost` there is about 23 while the day-bound is about
58, yet the true pairwise cost averages 16.7. An exact per-pair count would fix
it, but counting requires enumerating option pairs, which is what the memory
guard forbids on the large instances. Left as identified future work rather
than papered over with a tuning constant.

### Large instances

Measurement environment: the device VM has **3,915 MB of RAM** and 2 CPUs, and
each run is capped at 175 s. Both numbers bind below.

**`agh-fis-spr17`** — the overlap encoding **COMPLETES**. MEASURED, in an
isolated scope holding only `x`, C1, `q` and the overlap constraints:

| | measured |
|---|---:|
| overlap constraints emitted | **1,958,483** |
| of which arithmetic pair / class / pairwise clauses | 1,915,297 / 19,609 / 23,577 |
| pairs pairwise / arithmetic / skipped | 8,176 / 96,503 / 15,606 (= 120,285) |
| conflict pass / room pass | 3.85 s / 37.75 s |
| total | **45.3 s** |
| peak RSS | **1,052.6 MB** |
| estimated vs actual | 2,002,199 / 1,938,874 |

For comparison, Phase 3F's **sampled ESTIMATE** of the pairwise encoding on
this instance was ~150.9 M overlap clauses, and it never built. So the
formulation-size term is materially reduced — but that is a measurement
compared against an estimate, not two measurements, and the pairwise figure
was never obtained.

The **full** model build on `agh-fis-spr17` still **does not complete** within
175 s. MEASURED: both `_link_overlap` passes finish at 32.7 s and 1,088 MB, and
the run then times out in the later per-class and per-student loops (C8 over
100,732 room pairs, class limit, room capacity, availability, student clash,
demand). That is the separate bottleneck identified in the Phase 3C audit,
which this phase did not touch.

**`agh-fal17`** — **does NOT complete**, and the instance was stopped rather
than retried. MEASURED, isolated overlap-only scope: the conflict pass (129,653
pairs) completes in 45.4 s at 1,880 MB; the room pass does not. A sliced run
over `sorted()` room pairs processed **1,000,000 of 1,669,213** in 61 s
cumulative, reaching 5,660,988 overlap constraints and **3,400 MB**, and was
then **OOM-killed (SIGKILL)** during the next slice.

The binding constraint is the VM's 3,915 MB of RAM, not an artificial cap: the
`ulimit -v` of ~5.7 GB was never reached. So this is a limit of the measurement
environment on this instance, and it is **not** evidence that the encoding
cannot build `agh-fal17` on a larger machine — which is untested. Slice timings
fell (24.6 s, 12.3 s, 8.2 s, 2.4 s per slice) because `sorted()` groups pairs
by class and later slices are mostly structurally-hopeless skips, so no
per-pair rate extrapolation from them would be sound.

### Status of each claim

- **PROVEN** — projection equivalence of the composition, given the two halves;
  one-sided `q`; auxiliaries hard, assumption-free, non-relaxable, outside the
  objective and outside student attribution.
- **MEASURED** — the four-instance table; the pair partition; determinism under
  four hash seeds; identical cores, MUS and MCS key sets and identical `gamma`,
  OWA, `Theta_1`, Gini and `Z_eff` across all three modes on three controlled
  infeasible instances; the `agh-fis-spr17` overlap-only completion; the
  `agh-fal17` OOM.
- **PREDICTED** — Phase 3F's ~150.9 M / ~500.7 M pairwise clause counts for the
  two largest instances, and its 72x / 24.9x reduction figures. Still sampled
  estimates; the 72x figure is **not** what was measured.
- **NOT TESTED** — whether `agh-fis-spr17` builds in full given more time;
  whether `agh-fal17` builds on a larger machine; any solve-time or
  solution-quality effect; the ITC-2019 experiment matrix.

**Hybrid is not claimed to solve the scalability problem.** One of the two wall
instances now gets through its overlap stage on this hardware; the other does
not build here at all, and neither completes a full model build.

## Deliberately left alone

* **Non-deterministic emission order.** `conflict_pairs()` and
  `_room_sharing_pairs()` both return sets that are iterated directly, so the
  clause order already differs between processes under different
  `PYTHONHASHSEED` values (verified: identical counts, three different
  `bool_or` sequence hashes). Since the core CP-SAT returns for an infeasible
  model can depend on constraint order, a MUS or MCS result may not be
  bit-reproducible across processes. This predates the optimisation and is a
  separate research-reproducibility decision. Duplicate elimination does not
  address it and was not permitted to: it skips a pair already *seen*, which is
  independent of the order the pairs arrive in.

## How equivalence is verified

`solver/tests/test_link_overlap_equivalence.py`, 17 tests. The strongest
assertion is **ordered** sequence equality: the clauses CP-SAT actually
received are decoded back out of the proto via variable indices and compared,
in order, against a reference enumerator written from the mathematical
definition that never calls `TimeAssignment.overlaps`. That reference is
unchanged — it still enumerates every pair of both passes, duplicates
included — and the comparison applies a first-occurrence-wins
`drop_later_duplicates` to it, so the reference remains an independent
statement of the formulation and the deduplication rule is stated in exactly
one place. `test_duplicate_emissions_are_removed_keeping_the_first` additionally
checks, against the reference directly, that no clause is emitted twice and
that each survivor is the **first** occurrence at its original position. The
pair sequence is captured from the build itself rather than recomputed, so the
test does not depend on set iteration order; it passes under `PYTHONHASHSEED`
0, 1, 2 and 7. Seven further tests show that different option lists cannot
collide in the cache — differing in a later option, in values, in slots, in
weeks, or in order alone.

`solver/tests/test_overlap_dedup_equivalence.py`, 16 further tests, covers the
deduplication specifically: ordered equivalence against the pre-change
behaviour with later duplicates dropped, mathematical equivalence of the
feasible set, and that diagnosis still returns **valid** cores and
sufficiency-and-minimality-checked MCS candidates whose keys all live in
`jm.relaxables` with families in `ALL_FAMILIES`, with no `q` or `x` index among
the assumptions.
