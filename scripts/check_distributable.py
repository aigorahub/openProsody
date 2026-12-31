"""Check tracked product paths for private directories, local paths, or denied patterns."""

import os
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PRIVATE_PATH = {"private", "clients"}
LOCAL_PATH = re.compile(rb"(?:/Users/[A-Za-z0-9._-]+/|/Volumes/[A-Za-z0-9._ -]+/)")
AUDITED_ROOTS = {"src", "web", "docs", "tests", "skills", "r"}


def main() -> None:
    extra_pattern = os.environ.get("OPENPROSODY_DENY_PATTERN", "").strip()
    extra = re.compile(extra_pattern.encode(), re.IGNORECASE) if extra_pattern else None
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    failures = []
    for name in output.decode().split("\0"):
        if not name:
            continue
        path = Path(name)
        if set(path.parts) & PRIVATE_PATH:
            failures.append(name)
            continue
        if path.parts[0] not in AUDITED_ROOTS and len(path.parts) != 1:
            continue
        if not (ROOT / path).is_file():
            continue
        raw = (ROOT / path).read_bytes()
        if LOCAL_PATH.search(raw) or (extra is not None and extra.search(raw)):
            failures.append(name)
    if failures:
        raise SystemExit("Prohibited material in tracked product files: " + ", ".join(failures))
    print("No private paths or prohibited references in tracked product files")


if __name__ == "__main__":
    main()
