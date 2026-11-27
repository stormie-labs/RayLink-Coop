"""Report differences between engine HEAD and the engine-ci build inputs."""
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from ci_sync import CI, MAIN, SyncError, commit_id, source_delta


def main() -> int:
    try:
        source_delta(MAIN, CI, commit_id(MAIN)).show()
    except (SyncError, OSError) as exc:
        print(f"ci_gap: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
