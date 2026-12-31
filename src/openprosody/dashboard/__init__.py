"""Local dashboard launcher."""

import importlib.util
import subprocess
import sys
from pathlib import Path


def launch() -> int:
    if importlib.util.find_spec("streamlit") is None:
        raise ValueError("Install openprosody[dashboard] to launch the local dashboard")
    widget_file = Path(__file__).with_name("app.py")
    return subprocess.call([
        sys.executable, "-m", "streamlit", "run", str(widget_file),
        "--server.address=127.0.0.1", "--server.headless=true",
        "--browser.gatherUsageStats=false", "--server.showEmailPrompt=false",
    ])
