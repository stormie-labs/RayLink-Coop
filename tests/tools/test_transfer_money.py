"""Execute the engine's own game_object:transfer_money on the money it moves.

GiveMoneySafe and CScriptGameObject::TransferMoney are cut out of xrGame/script_game_object_inventory_owner.cpp and
compiled with fixtures/transfer_money.cpp. The call gate is a stub: each scenario sets its answer (Run, Request or
Refuse) by hand. When the gate answers Run the deciding process moves the amount that actually left the payer to the
receiver; a client's own actor only pays (Request); any other client call is refused.

The coop-host-* and server-map-* scenarios run the same arithmetic under the same stubbed Run answer; the prefix only
names the deciding process each mode relies on. They do not prove that the real gate answers Run on the co-op host or on
a map server: that routing is covered by the call table tests in tests/test_calls.cpp.

  COOP_ENGINE_SRC=<dir>  cut the functions out of this copy of engine/src instead (mutation checks)
"""
import os
import subprocess
from pathlib import Path

import pytest
from native_slice import ROOT, build, definition

SOURCE = "xrGame/script_game_object_inventory_owner.cpp"
FUNCTIONS = ["IC void GiveMoneySafe(", "void CScriptGameObject::TransferMoney("]

SCENARIOS = [
    *(f"{mode}-{case}" for mode in ("coop-host", "server-map") for case in (
        "moves", "whole-balance", "insufficient", "zero", "negative", "int-min", "same-owner", "over-cap", "up-to-cap",
        "null-receiver", "infinite-payer")),
    "client-request", "client-request-insufficient", "client-request-same-owner", "client-refuse",
]


@pytest.fixture(scope="module")
def transfer_runner(module_work):
    engine = Path(os.environ.get("COOP_ENGINE_SRC") or ROOT / "engine/src")
    (module_work / "transfer_money.inc").write_text(
        "\n\n".join(definition(engine / SOURCE, signature) for signature in FUNCTIONS), encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/transfer_money.cpp"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W4 /WX", [fixture],
                 module_work / "transfer_money.exe", includes=[module_work])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_transfer_moves_what_the_payer_lost(transfer_runner, scenario):
    run = subprocess.run([str(transfer_runner), scenario], capture_output=True, text=True, timeout=10, check=False)
    assert run.returncode == 0, f"exit {run.returncode:#x}\n" + run.stdout + run.stderr
