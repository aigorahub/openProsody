"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .cache import canonical_bytes, digest, write_bytes
from .schema import PATTERNS, require_distinct, resource_text


def _run_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--provider", choices=("all", "gemini", "elevenlabs", "local", "openai_compat", "plugin"))
    parser.add_argument("--score-local", action="store_true", help="Include paid scorers for local WAV inputs")


def _resolve(args: argparse.Namespace) -> dict:
    from .workflow import resolve_run

    return resolve_run(
        args.recipe, output=args.output, offline=args.offline,
        provider=args.provider, score_local=args.score_local,
    )


def _confirm_and_execute(args, resolver, summarize):
    from .workflow import run_confirmed

    plan = resolver()
    if args.command == "dialogue" and plan.get("kind") != "dialogue":
        raise ValueError("dialogue requires a dialogue recipe")
    confirmed_hash = args.plan_hash or plan["plan_hash"]
    if plan["plan_hash"] != confirmed_hash:
        raise ValueError("Plan changed after confirmation. Preview the new plan before running.")
    if plan["max_paid_calls"]:
        if args.yes:
            if args.plan_hash is None:
                raise ValueError("Use --yes with --plan-hash from dry-run")
        else:
            print(json.dumps(summarize(plan), indent=2))
            try:
                approved = input("Run this exact plan? Type yes to continue. ").strip() == "yes"
            except EOFError:
                approved = False
            if not approved:
                raise ValueError("Run was not confirmed")
    return run_confirmed(resolver, confirmed_hash, args.cache)


def _execute(args: argparse.Namespace) -> None:
    from .workflow import summary

    result = _confirm_and_execute(args, lambda: _resolve(args), summary)
    unit = "turns" if result.get("kind") == "dialogue" else "clips"
    print(json.dumps({unit: len(result[unit]), "paid_calls": result["paid_calls"]}))


def _provider_analysis(args: argparse.Namespace) -> None:
    from .analysis.pipeline import resolve_analysis

    def resolve():
        return resolve_analysis(
            args.mode, args.source, args.output, offline=args.offline, retries=args.max_retries,
            transcript=args.transcript, rubric=args.rubric, calibration=args.calibration,
            profile=args.profile, model=args.model, soft_pmfs=args.soft_pmfs, product=args.product, turns=args.turns,
            question_id=args.question_id,
        )

    def overview(plan):
        keys = ("plan_hash", "mode", "planned_requests", "max_paid_calls", "arms", "output")
        return {key: plan[key] for key in keys}

    if args.dry_run:
        print(json.dumps(overview(resolve()), indent=2))
    else:
        result = _confirm_and_execute(args, resolve, overview)
        print(json.dumps({"output": str(args.output), "paid_calls": result["paid_calls"]}))


def _analysis(args: argparse.Namespace) -> None:
    from .eval import evaluate

    output = args.output or args.manifest.with_name(
        "evaluation.json" if args.command == "eval" else "report.html"
    )
    require_distinct(args.manifest, output)
    raw = args.manifest.read_bytes()
    manifest = json.loads(raw)
    manifest_hash = digest(raw)
    if args.command == "eval":
        result = evaluate(manifest, ungrouped=args.ungrouped)
        result["manifest_sha256"] = manifest_hash
        data = canonical_bytes(result) + b"\n"
        for method, paired in result["paired_scores"].items():
            permutation = paired.get("permutation", {})
            if "no_ties_lower_bound" in permutation:
                print(f"{method}: exact p={permutation['p_two_sided']:g}, "
                      f"no-ties lower bound={permutation['no_ties_lower_bound']:g}. "
                      "Ties can raise the smallest attainable p-value.")
    else:
        from .report import render

        result = evaluate(manifest)
        evaluation_output = output.with_name("evaluation.json")
        require_distinct(args.manifest, evaluation_output)
        require_distinct(output, evaluation_output)
        if evaluation_output.is_file():
            try:
                previous = json.loads(evaluation_output.read_bytes())
            except ValueError:
                previous = None
            if isinstance(previous, dict) and "ungrouped_diagnostic" in previous:
                previous_hash = previous.get("manifest_sha256")
                if previous_hash == manifest_hash:
                    result["ungrouped_diagnostic"] = previous["ungrouped_diagnostic"]
                elif previous_hash is None:
                    result = evaluate(manifest, ungrouped=True)
        result["manifest_sha256"] = manifest_hash
        data = render(
            manifest, result, audio_root=args.manifest.resolve().parent, report_dir=output.resolve().parent
        ).encode()
        write_bytes(evaluation_output, canonical_bytes(result) + b"\n")
    write_bytes(output, data)
    print(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="openprosody")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Copy a packaged study recipe")
    init.add_argument("pattern", choices=PATTERNS)
    init.add_argument("path", type=Path)
    _run_args(commands.add_parser("dry-run", help="Validate a recipe and report its spend plan"))
    for name in ("run", "dialogue"):
        run = commands.add_parser(name, help="Execute an exact confirmed plan")
        _run_args(run)
        run.add_argument("--cache", type=Path, default=Path("runs/cache"))
        run.add_argument("--plan-hash")
        run.add_argument("--yes", action="store_true")
    for name in ("eval", "report"):
        command = commands.add_parser(name, help=f"Write the {name} result")
        command.add_argument("manifest", type=Path)
        command.add_argument("--output", type=Path)
        if name == "eval":
            command.add_argument("--ungrouped", action="store_true", help="Include the leakage diagnostic")
    analysis = commands.add_parser("analyze", help="Transcribe, extract evidence, or tag a recording")
    analysis.add_argument("mode", choices=("transcript", "evidence", "decisions"))
    analysis.add_argument("source", type=Path)
    analysis.add_argument("--output", type=Path, required=True)
    analysis.add_argument("--transcript", type=Path)
    analysis.add_argument("--turns", type=Path, help="Tag turns from a matching dialogue manifest")
    analysis.add_argument("--rubric", type=Path)
    analysis.add_argument("--profile")
    analysis.add_argument("--model")
    analysis.add_argument("--calibration", type=Path)
    analysis.add_argument("--soft-pmfs", type=Path)
    analysis.add_argument("--question-id")
    analysis.add_argument("--product")
    analysis.add_argument("--max-retries", type=int, default=0)
    analysis.add_argument("--cache", type=Path, default=Path("runs/cache"))
    analysis.add_argument("--offline", action="store_true")
    analysis.add_argument("--dry-run", action="store_true")
    analysis.add_argument("--yes", action="store_true")
    analysis.add_argument("--plan-hash")
    demo = commands.add_parser("demo", help="Replay a packaged synthetic study without network access")
    demo.add_argument("--output", type=Path, default=Path("runs/demo"))
    commands.add_parser("ui", help="Launch the local dashboard")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            with args.path.open("x", encoding="utf-8") as stream:
                stream.write(resource_text("patterns", args.pattern))
        elif args.command == "dry-run":
            from .workflow import summary

            print(json.dumps(summary(_resolve(args)), indent=2))
        elif args.command in {"run", "dialogue"}:
            _execute(args)
        elif args.command == "analyze":
            _provider_analysis(args)
        elif args.command == "demo":
            from .demo import replay

            print(replay(args.output))
        elif args.command in {"eval", "report"}:
            _analysis(args)
        else:
            from .dashboard import launch

            return launch()
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"openprosody: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
