"""Continuous engine start-to-start periods. No display or generated-frame inference."""
import csv
import json
import sys
from pathlib import Path


def summarize(hz: int, rows: list[tuple[int, int]]) -> dict:
    if hz <= 0 or len(rows) < 2 or rows[0][1] <= 0 or not 0 <= rows[0][0] <= rows[-1][0] < 2**32:
        raise ValueError("incomplete series")
    ticks = []
    for (frame, start), (following, end) in zip(rows, rows[1:]):
        if following != frame + 1 or end <= start or start - rows[0][1] >= 120 * hz:
            raise ValueError("discontinuous or surplus series")
        ticks.append(end - start)
    elapsed = rows[-1][1] - rows[0][1]
    if elapsed < 120 * hz:
        raise ValueError("incomplete series under 120 seconds")
    ordered = sorted(ticks)
    n = len(ticks)
    tail = (n + 99) // 100
    return {
        "metric": "engine start to start", "periods": n, "elapsed_s": elapsed / hz,
        "mean_ms": elapsed * 1000 / (hz * n), "mean_fps": n * hz / elapsed, "max_ms": ordered[-1] * 1000 / hz,
        "low_1_definition": "reciprocal mean duration of slowest ceil(N/100) periods",
        "low_1_fps": tail * hz / sum(ordered[-tail:]),
        "percentile_method": "nearest rank",
        **{f"p{p}_ms": ordered[(p * n + 99) // 100 - 1] * 1000 / hz
           for p in (50, 90, 95, 99)},
        "p999_ms": ordered[(999 * n - 1) // 1000] * 1000 / hz,
        "over_ms": {f"{v / 10:g}": sum(t * 10000 > v * hz for t in ticks)
                    for v in (167, 250, 333, 500, 1000)},
        "worst_start_frame": rows[ticks.index(ordered[-1])][0],
    }


def read(path: Path) -> dict:
    with path.open(encoding="ascii", newline="") as stream:
        lines = csv.reader(stream, strict=True)
        header = next(lines, None)
        if header is None or len(header) != 3:
            raise ValueError("invalid series header")
        key, hz, count = header
        if key != "qpc_hz" or next(lines, None) != ["frame", "start_qpc"]:
            raise ValueError("invalid series header")
        rows = [(int(frame), int(tick)) for frame, tick in lines]
        if len(rows) != int(count):
            raise ValueError("incomplete series row count")
        if not rows or not path.stem.endswith(f"_series_{rows[0][1]}"):
            raise ValueError("incomplete evidence: filename does not match first QPC start")
        return summarize(int(hz), rows)


if __name__ == "__main__":
    print(json.dumps(read(Path(sys.argv[1])), indent=2))
