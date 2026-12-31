"""Check tracked product paths for prohibited reference names."""

import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REFERENCE = re.compile(rb"theus(?:[-_ ]?av|[-_ ]?mono)", re.IGNORECASE)
PRIVATE_PATH = {"private", "clients"}
AUDITED_ROOTS = {"src", "web", "docs", "tests", "skills"}


def main() -> None:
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
        if (ROOT / path).is_file() and REFERENCE.search((ROOT / path).read_bytes()):
            failures.append(name)
    if failures:
        raise SystemExit("Prohibited material in product paths: " + ", ".join(failures))
    print("No prohibited references or private paths in tracked product files")


if __name__ == "__main__":
    main()
