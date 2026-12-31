"""Run the documented skill snippets with an installed, isolated CLI."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import openprosody


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/openprosody"
FENCE = re.compile(r"^\s*```([^\n`]*?)\s*\n(.*?)^```[ \t]*$", re.M | re.S)
COMMAND = re.compile(r"^\s*openprosody[ \t]+([a-z][a-z-]*)", re.M)
REQUIRED = {"demo", "init", "dry-run", "run", "eval", "report", "analyze"}


def main() -> None:
    executable = Path(sys.executable).parent / "openprosody"
    if (sys.prefix == sys.base_prefix or not executable.is_file()
            or Path(openprosody.__file__).resolve().is_relative_to(ROOT)):
        raise SystemExit("Run this script with a venv that contains the built distribution.")
    pages = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
    env = {
        key: value for key, value in os.environ.items()
        if key not in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "ELEVENLABS_API_KEY", "OPENPROSODY_PROFILES",
                       "BASH_ENV", "ENV", "PYTHONPATH", "PYTHONHOME"}
    }
    env["PATH"] = f"{executable.parent}{os.pathsep}{os.defpath}"
    env["PYTHONNOUSERSITE"] = "1"
    covered = set()
    count = 0

    # The caller runs this process and its children under the OS network restriction.
    with TemporaryDirectory(prefix="openprosody-skill-") as scratch:
        outside = Path(scratch).resolve()
        if outside.is_relative_to(ROOT):
            raise SystemExit("Set TMPDIR to a directory outside the checkout.")
        for page in pages:
            blocks = []
            commands = []
            for language, body in FENCE.findall(page.read_text()):
                calls = COMMAND.findall(body)
                if calls and language.strip() not in {"sh", "bash"}:
                    raise SystemExit(f"{page.name}: CLI commands must use a sh or bash block.")
                if language.strip() in {"sh", "bash"}:
                    blocks.append(body)
                    commands.extend(calls)
            if not commands:
                raise SystemExit(f"{page.name}: no CLI commands to verify.")
            directory = outside / page.stem
            directory.mkdir()
            subprocess.run(
                ["/bin/bash", "-euo", "pipefail", "-c", "\n".join(blocks)],
                cwd=directory, env=env | {"HOME": str(directory)}, check=True,
            )
            covered.update(commands)
            count += len(commands)
    if missing := REQUIRED - covered:
        raise SystemExit(f"Missing skill commands: {', '.join(sorted(missing))}")
    print(f"Verified {count} CLI commands in {len(pages)} skill pages with the installed distribution.")


if __name__ == "__main__":
    main()
