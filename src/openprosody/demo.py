"""Run the packaged speech and response fixtures through the offline workflow."""

import base64
import json
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

from .cache import canonical_bytes, write_bytes
from .eval import evaluate
from .report import render
from .schema import resolved_plan, validate_recipe
from .workflow import run_confirmed


def replay(output: Path) -> Path:
    output = output.resolve()
    records = json.loads(files("openprosody").joinpath("demo_cache.json").read_text())
    recipe = validate_recipe(records["recipe"])
    recipe["output"] = {"dir": str(output)}
    recipe["input_paths"] = []
    with TemporaryDirectory(prefix="openprosody-demo-") as directory:
        cache = Path(directory)
        for key, data in records["responses"].items():
            write_bytes(cache / key[:2] / key[2:], base64.b64decode(data, validate=True))

        def resolve():
            return resolved_plan(recipe, offline=True)

        manifest = run_confirmed(resolve, resolve()["plan_hash"], cache)
        result = evaluate(manifest)
        write_bytes(output / "evaluation.json", canonical_bytes(result) + b"\n")
        if "tags" in records:
            write_bytes(output / "decision_tags.json", canonical_bytes(records["tags"]) + b"\n")
        report = render(manifest, result, audio_root=output, report_dir=output)
        path = output / "report.html"
        write_bytes(path, report.encode())
        return path
