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
    evaluate.add_argument("--traces", type=Path, help="collector trace array for argument-aware checks")
    evaluate.add_argument("--strict", action="store_true", help="exit 1 if any run fails or errors")
    demo = sub.add_parser("run-demo", help="record and score six local scripts")
    demo.add_argument("--cases", type=Path, default=Path("examples/cases.json"))
    demo.add_argument("--out-dir", type=Path)
    demo.add_argument("--strict", action="store_true")
    experiment = sub.add_parser("experiment", help="run a seeded synthetic fault experiment")
    experiment.add_argument("--cases", type=Path, default=Path("examples/cases-strict.json"))
    experiment.add_argument("--seed", type=int, default=42)
    experiment.add_argument("--repeats", type=int, default=3)
    experiment.add_argument("--out-dir", type=Path)
    live = sub.add_parser("live", help="evaluate local Ollama agents")
    live.add_argument("--model", choices=["qwen3:8b", "qwen3:4b"], default="qwen3:8b")
    live.add_argument("--seed", type=int, default=42)
    live.add_argument("--repeats", type=int, default=1)
    live.add_argument("--mode", choices=["clean", "transient-error", "both"], default="clean")
    live.add_argument("--out-dir", type=Path)
    live.add_argument("--num-predict", type=int, choices=[512, 1024, 2048], default=512)
    live.add_argument("--parsing", choices=["strict", "think-suffix"], default="strict")
    args = parser.parse_args(argv)
    try:
        if args.command == "live":
            from uuid import uuid4
            from .live import OllamaClient, ProviderError, execute_live
            folder = args.out_dir or Path("outputs") / uuid4().hex
            if folder.exists():
                raise ValueError("output directory already exists")
            try:
                cases, runs, traces, report, manifest = execute_live(
                    OllamaClient(), args.model, args.seed, args.repeats, args.mode, args.num_predict, args.parsing
                )
            except ProviderError as exc:
                print(f"veritas: {exc}", file=sys.stderr)
                return 2
            folder.mkdir(parents=True, exist_ok=False)
            for filename, data in [("cases.json", cases), ("runs.json", runs),
                                   ("traces.json", traces), ("report.json", report),
                                   ("live.json", manifest)]:
                (folder / filename).write_text(
                    json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8"
                )
            print(json.dumps({"evaluation": report["summary"], "live": manifest["summary"]}, indent=2))
            for run in report["runs"]:
                print(f"{run['status'].upper():5} {run['run_id']}")
            print(f"Wrote {folder}")
            return 0
        if args.command == "experiment":
            from uuid import uuid4
            from .experiments import run_experiment

            folder = args.out_dir or Path("outputs") / uuid4().hex
            runs, traces, report, experiment = run_experiment(
                _load(args.cases), args.seed, args.repeats
            )
            folder.mkdir(parents=True, exist_ok=False)
            for filename, data in [("runs.json", runs), ("traces.json", traces),
                                   ("report.json", report), ("experiment.json", experiment)]:
                (folder / filename).write_text(
                    json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8"
                )
            print(json.dumps(experiment["summary"], indent=2))
            print(f"Wrote {folder}")
            return 0
        cases = parse_cases(_load(args.cases))
        if args.command == "run-demo":
            from uuid import uuid4
            from .demo import execute_demo

            folder = args.out_dir or Path("outputs") / uuid4().hex
            runs, traces = execute_demo()
            report = evaluate_batch(cases, parse_runs(runs), traces)
            folder.mkdir(parents=True, exist_ok=False)
            for filename, data in [("runs.json", runs), ("traces.json", traces)]:
                (folder / filename).write_text(
                    json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8"
                )
            args.out = folder / "report.json"
            print(f"Recorded runs and traces in {folder}")
        else:
            if args.out and args.out.resolve() in [p.resolve() for p in (args.cases, args.runs, args.traces) if p]:
                raise ContractError("output must not overwrite an input file")
            report = evaluate_batch(cases, parse_runs(_load(args.runs)), _load(args.traces) if args.traces else None)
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
