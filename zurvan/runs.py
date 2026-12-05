"""Run files: one CSV per measurement run, in runs/ in the repository."""

import csv
import pathlib
import re
import time

RUNS_DIR = pathlib.Path(__file__).resolve().parent.parent / "runs"


def new_run_path(setup: str, directory: pathlib.Path = RUNS_DIR) -> pathlib.Path:
    """Returns an unused path for a new run of `setup`, named `<date>_<time>_<setup>.csv`.

    If two runs of a setup end in the same second, the second gets `_2`, the next `_3`, and so on.
    """
    safe_setup = re.sub(r"[^A-Za-z0-9._-]+", "-", setup).strip("-") or "unnamed"
    stem = f"{time.strftime('%Y%m%d_%H%M%S')}_{safe_setup}"
    path, n = directory / f"{stem}.csv", 1
    while path.exists():
        n += 1
        path = directory / f"{stem}_{n}.csv"
    return path


def write_rows(path: pathlib.Path, rows: list[dict]) -> None:
    """Writes rows to a new CSV file, with the first row's keys as the header."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
