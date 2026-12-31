"""Render a static report with adjacent local audio files."""

from __future__ import annotations

import html
import json
import os
import re
from importlib.resources import files
from pathlib import Path
from string import Template
from urllib.parse import quote


def render(manifest: dict, evaluation: dict, *, audio_root: Path, report_dir: Path) -> str:
    escape = html.escape
    rows = []
    for clip in manifest["clips"]:
        audio = clip.get("audio", "")
        player = ""
        if re.fullmatch(r"audio/[a-f0-9]{64}\.wav", audio):
            link = quote(os.path.relpath(audio_root / audio, report_dir))
            player = f'<audio controls preload="none" src="{escape(link)}"></audio>'
        columns = [
            clip["voice_id"], clip.get("language") or "Unspecified", clip["delivery"],
            clip.get("transcript") or "Unchecked",
        ]
        rows.append("<tr>" + "".join(f"<td>{escape(value)}</td>" for value in columns) + f"<td>{player}</td></tr>")
    paired = evaluation["paired_scores"]
    summary = f"{evaluation['clips_evaluated']} clips evaluated. "
    exact_bounds = {
        method: result["permutation"]["no_ties_lower_bound"] for method, result in paired.items()
        if "no_ties_lower_bound" in result.get("permutation", {})
    }
    if exact_bounds:
        summary += "Exact two-sided no-ties lower bounds: " + ", ".join(
            f"{name} {bound:g}" for name, bound in exact_bounds.items()
        ) + ". Ties can raise the smallest attainable p-value."
    template = Template(files("openprosody.report").joinpath("template.html").read_text())
    return template.substitute(
        title=escape(manifest["study"]), question=escape(manifest["question"]), summary=escape(summary),
        statistics=escape(json.dumps(evaluation, indent=2, ensure_ascii=False)),
        rows="\n".join(rows),
    )
