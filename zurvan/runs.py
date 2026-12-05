"""Run files: one CSV per measurement run, in runs/ in the repository."""

import csv
import pathlib
import re
import time

RUNS_DIR = pathlib.Path(__file__).resolve().parent.parent / "runs"


def new_run_path(setup: str, directory: pathlib.Path = RUNS_DIR) -> pathlib.Path:
    """Returns a path for a new run of `setup`, named `<date>_<time>_<setup>.csv`."""
    safe_setup = re.sub(r"[^A-Za-z0-9._-]+", "-", setup).strip("-") or "unnamed"
    return directory / f"{time.strftime('%Y%m%d_%H%M%S')}_{safe_setup}.csv"


def write_rows(path: pathlib.Path, rows: list[dict]) -> None:
    """Writes rows to a new CSV file, with the first row's keys as the header."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
