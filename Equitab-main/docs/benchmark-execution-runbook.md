# Benchmark execution runbook

How to run the frozen ITC-2019 matrix on a persistent host. The experimental
policy lives in `docs/itc2019-experimental-protocol.md` and is **not** changed
by anything here; this file is only about execution.

## Why it is not run from the authoring session

| | authoring session | needed |
|---|---|---|
| CPUs | 2 | ≥ 2 (protocol fixes `workers: 2`) |
| RAM | 3,915 MB | ≥ 8 GB — `muni-fsps-spr17c` alone peaked at 3,062 MB, and the benchmark reaches 8,813 classes |
| max uninterrupted run | **180 s per shell call**, background processes killed | hours |
| measured cheapest cell | **145.8 s** (smallest instance, baseline, no diagnosis) | — |
| cells | 576 across three configurations | — |

A cell that exceeds 180 s there is killed mid-cell and writes nothing, so the
matrix cannot be completed by slicing. Run it where a process can live for
hours.

## Before you start

1. **Resolve `frontend/package-lock.json`.** It carries an unattributed
   four-line change (see protocol §18.7). Commit it or restore it, then confirm
   `git status --short` is **empty**. A dirty tree makes every record carry
   "measured with uncommitted changes to TRACKED files", and those rows cannot
   claim a clean commit.
2. Verify the data:
   ```
   cd data/itc2019
   sha256sum -c SHA256SUMS            # expect: 36 x OK
   cd ../..
   ```
   On Windows without `sha256sum`, PowerShell:
   ```powershell
   Get-Content SHA256SUMS | ForEach-Object {
     $h,$f = $_ -split '\s+',2
     $a = (Get-FileHash $f.Trim() -Algorithm SHA256).Hash.ToLower()
     if ($a -ne $h) { "MISMATCH $f" } else { "OK $f" }
   }
   ```
3. Pin the hash seed. Set it **in the environment**, not in the config:
   ```powershell
   $env:PYTHONHASHSEED = "0"          # PowerShell
   ```
   ```bash
   export PYTHONHASHSEED=0            # bash
   ```
   Set iteration order inside the solver is not pinned, so a core or an MCS may
   legitimately differ between processes that differ only in this value. It is
   recorded on every record; set it so the record means something.
4. Confirm the commit you are measuring:
   ```
   git rev-parse HEAD
   ```

## The three runs

Run from the repository root. Each writes to `results/raw/`, `results/summary/`
and `results/logs/` with a timestamp and experiment id in the filename, so **a
run never overwrites a previous one**.

```
python -m experiments.cli validate --config experiments/configs/benchmark_itc2019_repair_two_level.yaml
python -m experiments.cli run      --config experiments/configs/benchmark_itc2019_repair_two_level.yaml --out results

python -m experiments.cli validate --config experiments/configs/benchmark_itc2019_repair_course_control.yaml
python -m experiments.cli run      --config experiments/configs/benchmark_itc2019_repair_course_control.yaml --out results

python -m experiments.cli validate --config experiments/configs/benchmark_itc2019_timetable_only.yaml
python -m experiments.cli run      --config experiments/configs/benchmark_itc2019_timetable_only.yaml --out results
```

Expected cell counts from `validate`: **252**, **252**, **72**.

Order matters only in that the primary run should finish before the RQ4
control, so that a partial batch is still a coherent primary result.

### Running in chunks, and resuming

Records are appended per cell with `flush()` + `fsync()`, so a killed run keeps
every cell it had already measured. To resume, or to split a run across
sessions, reuse the id and timestamp and advance the cell window:

```
python -m experiments.cli run --config experiments/configs/benchmark_itc2019_repair_two_level.yaml \
  --out results --experiment-id b4two000001 --stamp 20261009T0900Z --from-cell 0 --to-cell 60
python -m experiments.cli run --config experiments/configs/benchmark_itc2019_repair_two_level.yaml \
  --out results --experiment-id b4two000001 --stamp 20261009T0900Z --from-cell 60 --to-cell 120
```

`--from-cell/--to-cell` is a half-open window `[from, to)` over the order
`plan` prints — verified against the implementation, which slices
`all_cells[max(0, from_cell) : min(len, to_cell)]`, so consecutive windows must
share a boundary (`0:60`, then `60:120`) and never overlap.

Reusing `--experiment-id` **and** `--stamp` appends to one results file: the raw
file is opened in append mode and every record is `flush()`ed and `fsync()`ed as
it is written, so a killed run keeps every cell it had already measured and a
resume adds to the same file rather than replacing it. Changing either value
starts a new file.

Two things to know about that, both verified in the code rather than assumed:

- **Raw records are append-only; the summary is not.** `results/summary/*.json`,
  `*.csv` and `*.config.json` are rewritten on each invocation that shares the
  id and stamp, because they are derived. The raw JSONL is never truncated.
  Re-derive a summary at any time with
  `python -m experiments.cli summarise --raw results/raw/<file>.jsonl`.
- **Reusing an id across different configurations does not collide**, because
  the filename is `<stamp>__<config-name>__<experiment-id>`. Don't do it anyway:
  `experiment_id` is what identifies one experiment in the records, and sharing
  it across configurations makes the two experiments indistinguishable in any
  pooled read.

Use `plan` to see the exact cell order before slicing:

```
python -m experiments.cli plan --config experiments/configs/benchmark_itc2019_repair_two_level.yaml
```

## After every chunk — integrity gate

```
python -m experiments.check_batch_integrity results/raw/<the file you just wrote>.jsonl
```

Exit status 0 means every check passed; 1 means at least one failed, and the
failing check names are printed. **A failure means stop and investigate, not
re-run until green.** The 20 checks are the Phase 4B §14 checklist: duplicate
ids, missing SHA-256, wrong encoding, missing population label, zero
substituted for N/A equity, an exhaustive claim on a truncated enumeration, a
proven-minimum label, OPTIMAL on a timed-out row, negative timings or counts,
impossible constraint counts, missing methods, the modelled-subset statement,
missing commit, induction provenance, a single pre-registered β, two-level
level-2 reporting, mixed granularity in one file, and rows measured from a
dirty tree.

Two checks will legitimately fail on a partial chunk and pass on a complete
one: *"all five methods present for every instance"*, and nothing else should.

## What not to do

- Do not raise a resource limit because an instance times out. A timeout is a
  result; record it.
- Do not change β, or tune it per instance.
- Do not switch encoding; the matrix is `hybrid` throughout.
- Do not pool the two-level and course-level results files.
- Do not delete or overwrite a raw file, including one from a failed run.
- Do not edit a pre-registered configuration to chase a result.

## Expected runtime

Unknown, and deliberately not estimated: the only measured cell took 145.8 s on
the smallest student-bearing instance with no diagnosis, and the diagnosis and
repair budgets alone permit 1,500 s per cell. Treat 576 cells as a
multi-day job, run it in chunks, and gate each chunk with the integrity check.
