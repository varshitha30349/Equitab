# Experiment results

Three directories, written by `experiments.runner`:

- `raw/`     one JSONL file per experiment run. One line per experiment record.
- `summary/` aggregated CSV/JSON derived from `raw/`. Derived, never authored.
- `logs/`    the human-readable log of each run, including every solver status.

File names carry a UTC timestamp and the experiment id, so **a run never
overwrites a previous one**. If you want to delete results, delete them
deliberately; nothing here is garbage-collected automatically.

## What the files are not

A record in `raw/` is a measurement of this machine, on this instance, at this
commit. It is not a benchmark result unless `instance_is_benchmark` is true,
which is only set when an actual ITC-2019 file was parsed and validated.

A record whose `truncated` field is true stopped on a budget. Its candidate set
is a subset of the minimal correction sets, and its minimum cardinality is the
smallest *observed*, not the minimum.

## Orphan logs

Two runs here have a `logs/` entry and a `summary/*.config.json` but no
`raw/*.jsonl`: `...__lambda_sweep__723fe4bcaf51` and
`...__lambda_sweep__6368420647e5`. Both were killed by the development
environment's step timeout before any cell finished, at a point when records
were still written in one batch at the end of a run. They are kept rather than
tidied away, because deleting the evidence of an interrupted run is how a
results directory comes to look tidier than the work that produced it.

Records are now appended **per cell**, so an interrupted run keeps every cell
it completed.
