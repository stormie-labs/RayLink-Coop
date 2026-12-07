"""Shared minimal project for offline package tests."""
import shutil
from pathlib import Path
from typing import Optional

from gate_support import copy_tools


def put(root: Path, name: str, body: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def project(work: Path, sets: Optional[Path]) -> Path:
    """A small project the packager accepts, with `sets` as its tools/sets.txt (None: no declaration at all)."""
    root = work / "project"
    inputs = {
        "gamedata/scripts/coop_main.script": "-- Package fixture.\n",
        "gamedata_gamma/scripts/coop_mods_fixture.script": "-- Build set fixture.\n",
        "engine/gamedata/scripts/axr_main.script": "-- Engine package fixture.\n",
        "engine/src/xrCoop/coop_protocol.h": "constexpr auto kProtocolVersion = 33;\n",
        "fomod/ModuleConfig.xml": "<config/>\n",
        "fomod/info.xml": "<fomod><Version>0.0.0</Version></fomod>\n",
        "packaging/readme_gamma.txt": "The package fixture includes three parts.\n",
    }
    for name, body in inputs.items():
        put(root, name, body)
    (root / "tools").mkdir()
    # the packager and the writer of the parts text it runs, with what that writer imports
    copy_tools(root, "package.ps1", "release.py", "check_sets.py", "check_layers.py")
    if sets is not None:
        shutil.copy2(sets, root / "tools" / "sets.txt")
    return root
