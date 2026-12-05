"""Tests for run files. They don't need the board or the headset."""

from zurvan.runs import new_run_path, write_rows


def test_run_paths_dont_overwrite(tmp_path):
    first = new_run_path("vd hotspot", tmp_path)
    write_rows(first, [{"a": 1}])
    second = new_run_path("vd hotspot", tmp_path)
    assert first.name.endswith("_vd-hotspot.csv")
    assert second != first and not second.exists()
