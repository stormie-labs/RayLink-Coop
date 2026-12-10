import json
from pathlib import Path
import subprocess
import sys

import pytest

from travel_roundtrip import analyze


def stream(role="client", mode="server", pid=42, steps=4):
    lines = []
    for step in range(1, steps + 1):
        maps = ("l01_escape", "l02_garbage")[::1 if step % 2 else -1]
        marker = f"[travel-step] run=Round_1 step={step} from={maps[0]} to={maps[1]}"
        lines.append(marker + " edge=begin")
        for offset, event in enumerate(("request", "host_arrived" if role == "host" else "live")):
            lines.append(f"[travel] pid={pid} seq={step} qpc={step*100+offset} freq=1000 "
                         f"mode={mode} role={role} epoch={step} event={event} reason=fixture")
        lines.append(marker + " edge=arrived")
    return lines


def map_log():
    return [f"[travel-map] run=Round_1 step={step} map={level} pid={100 + step}"
            for step, level in enumerate(("l02_garbage", "l01_escape") * 2, 1)]


def test_server_player_and_group_players():
    solo = analyze([stream()], map_log(), rounds=2)
    assert solo["status"] == "complete"
    assert [row["entry"] for row in solo["players"][0]["steps"]] == [
        "first_observed", "first_observed", "repeat", "repeat",
    ]
    paired = analyze([stream("host", "coop", 7), stream("client", "coop", 8)], rounds=2)
    assert paired["status"] == "complete"
    assert [row["step"] for row in paired["matched_steps"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("kind", ["wrong-map", "truncated", "second-attempt", "foreign-pid", "clock-reset", "wrong-role"])
def test_incomplete_or_ambiguous_evidence(kind):
    lines = stream()
    maps = map_log()
    if kind == "wrong-map":
        maps[0] = maps[0].replace("l02_garbage", "l01_escape")
    elif kind == "truncated":
        lines.pop()
    elif kind == "second-attempt":
        lines.insert(3, lines[2].replace("seq=1", "seq=9"))
    elif kind == "foreign-pid":
        lines[2] = lines[2].replace("pid=42", "pid=43")
    elif kind == "clock-reset":
        lines[5] = lines[5].replace("qpc=200", "qpc=0")
    else:
        lines[2] = lines[2].replace("event=live", "event=host_arrived")
    assert analyze([lines], maps, rounds=2)["status"] == "incomplete"



@pytest.mark.parametrize("record", ["FATAL ERROR", "SCRIPT ERROR", "SCRIPT RUNTIME ERROR"])
def test_failed_logs_reject_otherwise_complete_rounds(record):
    assert analyze([stream() + [record]], map_log(), rounds=2)["status"] == "incomplete"


def test_does_not_accept_prepared_in_place_of_request():
    lines = stream()
    lines[1] = lines[1].replace("event=request", "event=prepared")
    assert analyze([lines], map_log(), rounds=2)["status"] == "incomplete"


def test_requires_exact_number_of_rounds():
    assert analyze([stream()], map_log(), rounds=3)["status"] == "incomplete"


def test_cli_requires_rounds_and_retains_incomplete_json(tmp_path):
    player = tmp_path / "player.log"
    observer = tmp_path / "observer.log"
    player.write_text("\n".join(stream()), encoding="ascii")
    observer.write_text("\n".join(map_log()), encoding="ascii")
    script = Path(__file__).with_name("travel_roundtrip.py")
    command = [sys.executable, "-B", str(script), "--map-log", str(observer), str(player)]
    no_rounds = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert no_rounds.returncode != 0
    incomplete = subprocess.run(command + ["--rounds", "3"], capture_output=True, text=True, timeout=10)
    assert incomplete.returncode != 0
    assert json.loads(incomplete.stdout)["status"] == "incomplete"
