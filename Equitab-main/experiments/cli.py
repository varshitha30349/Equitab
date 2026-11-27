"""
Command line entry point.

    python -m experiments.cli validate  --config experiments/configs/<f>.yaml
    python -m experiments.cli run       --config experiments/configs/<f>.yaml
    python -m experiments.cli plan      --config experiments/configs/<f>.yaml
    python -m experiments.cli summarise --raw results/raw/<f>.jsonl

`validate` and `plan` touch no solver and are safe to run anywhere; use them
before committing a machine to a long sweep.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import config as config_mod


def _progress(stage: str, data: Dict[str, Any]) -> None:
    if stage in ("planned", "cell_start", "cell_done", "finished"):
        print(f"  [{stage}] {json.dumps(data, sort_keys=True, default=str)}", flush=True)


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        cfg = config_mod.load(args.config)
    except config_mod.ConfigError as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return 2
    print(f"{cfg.name}: valid, {len(cfg.cells())} cells")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    cfg = config_mod.load(args.config)
    cells = cfg.cells()
    print(f"{cfg.name}: {len(cells)} cells")
    for c in cells:
        print(
            f"  {c['instance'].label:14s} {c['method']:24s} "
            f"{c['granularity']:10s} lambda={c['lambda_value']} rep={c['run_index']}"
        )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from . import runner as runner_mod

    cfg = config_mod.load(args.config)
    base_dir = args.base_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    art = runner_mod.run_experiment(
        cfg,
        out_root=args.out,
        base_dir=base_dir,
        progress=None if args.quiet else _progress,
        echo=not args.quiet,
        experiment_id=args.experiment_id,
        stamp=args.stamp,
        from_cell=args.from_cell,
        to_cell=args.to_cell,
    )
    print(json.dumps(art.as_dict(), indent=2, sort_keys=True, default=str))
    failures = sum(1 for r in art.records if r.status == "error")
    return 1 if failures else 0


def cmd_summarise(args: argparse.Namespace) -> int:
    from . import record as record_mod
    from . import summarize as summarize_mod

    records = record_mod.read_jsonl(args.raw)
    summary = summarize_mod.summarise(records)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, sort_keys=True, default=str)
        print(f"wrote {args.out}")
    else:
        print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="experiments", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="check a configuration without running it")
    v.add_argument("--config", required=True)
    v.set_defaults(func=cmd_validate)

    pl = sub.add_parser("plan", help="list the cells a configuration would run")
    pl.add_argument("--config", required=True)
    pl.set_defaults(func=cmd_plan)

    r = sub.add_parser("run", help="execute an experiment")
    r.add_argument("--config", required=True)
    r.add_argument("--out", default="results")
    r.add_argument("--base-dir", default=None)
    r.add_argument("--quiet", action="store_true")
    r.add_argument(
        "--experiment-id",
        default=None,
        help="reuse an id so several invocations append to one results file",
    )
    r.add_argument(
        "--stamp",
        default=None,
        help="reuse the timestamp component of the output file names",
    )
    r.add_argument("--from-cell", type=int, default=0)
    r.add_argument("--to-cell", type=int, default=None)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("summarise", help="re-aggregate a raw results file")
    s.add_argument("--raw", required=True)
    s.add_argument("--out", default=None)
    s.set_defaults(func=cmd_summarise)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
