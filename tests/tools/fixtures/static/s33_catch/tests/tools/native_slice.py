from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def scratch(name: str = "slice") -> Path:
    """The work fixture's folder, one per call."""
    return ROOT / "temp" / "pytest_tools" / name


CACHE = ROOT / "temp" / "cache"
