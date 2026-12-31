"""Copy the repository's discovery files into the built documentation."""

from pathlib import Path
import shutil


def on_post_build(config):
    root = Path(config.config_file_path).resolve().parent
    for name in ("llms.txt", "llms-full.txt"):
        shutil.copyfile(root / name, Path(config.site_dir) / name)
