"""Copy the packaged recipes and decision rubric into the static web lab."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openprosody.analysis.decisions import MODEL, validate_rubric
from openprosody.schema import load_prompt, yaml_mapping

SOURCE = ROOT / "src/openprosody/patterns"
TARGET = ROOT / "web/patterns"


def describe(name: str, recipe: dict) -> dict:
    entry = {"name": name, "file": f"{name}.yaml", "question": " ".join(recipe["question"].split())}
    if recipe.get("kind") == "dialogue":
        return entry | {
            "kind": "conversation", "speakers": len(recipe["participants"]), "turns": len(recipe["turns"]),
            "recording": recipe["recording"]["preset"],
        }
    return entry | {
        "kind": "clips", "voices": len(recipe["voices"]), "texts": len(recipe["texts"]),
        "deliveries": len(recipe["deliveries"]), "languages": recipe["languages"],
    }


def sentences(recipes: dict[str, dict]) -> dict[str, str]:
    texts = recipes["minimal_pairs"]["texts"] + recipes["cross_dialect"]["texts"]
    return {text["language"]: text["text"] for text in texts}


def speech(recipes: dict[str, dict]) -> dict[str, dict]:
    voices = [voice for recipe in recipes.values() for voice in recipe.get("voices", recipe.get("participants", []))]
    return {
        provider: {
            "model": next(voice["model"] for voice in voices if voice["provider"] == provider),
            "voices": list(dict.fromkeys(voice["voice_id"] for voice in voices if voice["provider"] == provider)),
        }
        for provider in ("gemini", "elevenlabs")
    }


def expected_files() -> dict[str, bytes]:
    # A static host cannot list a folder, so the page needs an index of the recipes.
    files = {path.name: path.read_bytes() for path in sorted(SOURCE.glob("*.yaml"))}
    recipes = {name.removesuffix(".yaml"): yaml_mapping(data.decode(), name) for name, data in files.items()}
    pairs = recipes["minimal_pairs"]
    index = {
        "schema_version": 1,
        "recipes": [describe(name, recipe) for name, recipe in recipes.items()],
        "sentences": sentences(recipes),
        "deliveries": {item["id"]: {"direction": item["direction"], "tag": item["tag"]} for item in pairs["deliveries"]},
        "speech": speech(recipes),
        "decision": {"model": MODEL, "questions": validate_rubric(load_prompt("decision_rubric")["questions"])},
    }
    files["index.json"] = (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode()
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if web/patterns differs from the package")
    check = parser.parse_args().check
    expected = expected_files()
    found = {path.name: path.read_bytes() for path in TARGET.iterdir()} if TARGET.is_dir() else {}
    differences = sorted(name for name in expected.keys() | found.keys() if expected.get(name) != found.get(name))
    if check:
        if differences:
            raise SystemExit("web/patterns differs from the package: " + ", ".join(differences))
        print(f"web/patterns matches all {len(expected) - 1} packaged recipes")
        return
    TARGET.mkdir(parents=True, exist_ok=True)
    for name in differences:
        if name in expected:
            (TARGET / name).write_bytes(expected[name])
        else:
            (TARGET / name).unlink()
    print(f"Synced {len(expected) - 1} recipes into web/patterns")


if __name__ == "__main__":
    main()
