"""Exercise the installed command outside the checkout using recorded test responses."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


RECORDS = Path(__file__).resolve().parents[1] / "tests/fixtures/replay.json"


def prepare(executable: Path, directory: Path) -> Path:
    subprocess.run([executable, "init", "minimal_pairs", "study.yaml"], cwd=directory, check=True)
    source = directory / "study.yaml"
    recipe = yaml.safe_load(source.read_text())
    recipe["voices"] = [*recipe["voices"][:2], *recipe["voices"][-2:]]
    source.write_text(yaml.safe_dump(recipe, sort_keys=False), encoding="utf-8")
    return source


def main() -> None:
    executable = Path(sys.executable).with_name("openprosody")
    with tempfile.TemporaryDirectory(prefix="openprosody-replay-") as scratch:
        directory = Path(scratch)
        prepare(executable, directory)
        fixtures = json.loads(RECORDS.read_text())
        cache = directory / "cache"
        for key, encoded in fixtures["responses"].items():
            assert len(key) == 64
            path = cache / key[:2] / key[2:]
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(base64.b64decode(encoded, validate=True))
        env = {
            name: value for name, value in os.environ.items()
            if name not in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ELEVENLABS_API_KEY", "PYTHONPATH")
        }

        def command(*args: str, check: bool = True):
            return subprocess.run(
                [executable, *args], cwd=directory, check=check,
                capture_output=True, text=True, env=env,
            )

        opts = ("study.yaml", "--offline", "--provider", "all")
        plan = json.loads(command("dry-run", *opts).stdout)
        assert plan["max_paid_calls"] == 0
        assert plan["provider_calls"] == {"gemini": 36, "elevenlabs": 4}
        refused = command("run", *opts, "--cache", "missing", check=False)
        assert refused.returncode != 0 and "Offline cache miss" in refused.stderr
        assert not (directory / "runs").exists()

        def replay() -> dict[str, str]:
            result = json.loads(command("run", *opts, "--cache", "cache", "--plan-hash", plan["plan_hash"]).stdout)
            assert result == {"clips": 8, "paid_calls": 0}
            manifest = "runs/minimal_pairs/manifest.json"
            command("eval", manifest, "--ungrouped")
            command("report", manifest)
            out = directory / "runs/minimal_pairs"
            data = json.loads((out / "manifest.json").read_text())
            assert {row["engine"] for row in data["clips"]} == {"gemini", "elevenlabs"}
            assert all(row["heard_word_match"] for row in data["clips"])
            assert all(
                set(row["scores"]) == {"direct_audio", "decision_plain", "decision_annotated"}
                for row in data["clips"]
            )
            assert len({row["id"] for row in data["clips"]}) == 8
            files = {
                str(path.relative_to(out)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in out.rglob("*") if path.is_file()
            }
            expected = {row["audio"]: row["audio_sha256"] for row in data["clips"]}
            assert files.keys() == expected.keys() | {"manifest.json", "evaluation.json", "report.html"}
            assert all(files[path] == sha for path, sha in expected.items())
            return files

        first = replay()
        assert replay() == first
        print(f"Installed CLI replayed 8 clips and 3 reports byte for byte with no outbound calls and {len(fixtures['responses'])} cache responses")


if __name__ == "__main__":
    main()
