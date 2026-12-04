"""A fixture test file of the tiny tree."""
from pathlib import Path


def test_root_is_a_folder():
    assert Path(__file__).resolve().parents[2].is_dir()
