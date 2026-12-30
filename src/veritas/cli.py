from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .contracts import ContractError, parse_cases, parse_runs
from .engine import evaluate_batch


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ContractError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _bad_constant(value):
    raise ContractError(f"nonstandard JSON constant: {value}")


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_pairs, parse_constant=_bad_constant)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="veritas", description="Evaluate recorded agent runs against separate trusted case specifications")
    sub = parser.add_subparsers(dest="command", required=True)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--cases", type=Path, required=True)
    evaluate.add_argument("--runs", type=Path, required=True)
    evaluate.add_argument("--out", type=Path)
    evaluate.add_argument("--strict", action="store_true", help="exit 1 if any run fails or errors")
    args = parser.parse_args(argv)
    try:
        if args.out and args.out.resolve() in (args.cases.resolve(), args.runs.resolve()):
            raise ContractError("output must not overwrite an input file")
        report = evaluate_batch(parse_cases(_load(args.cases)), parse_runs(_load(args.runs)))
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        print(json.dumps(report["summary"], indent=2))
        for run in report["runs"]:
            print(f"{run['status'].upper():5} {run['run_id']}")
        if args.out:
            print(f"Wrote {args.out}")
        return int(args.strict and report["summary"]["pass"] != report["summary"]["total"])
    except (OSError, ValueError) as exc:
        print(f"veritas: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
