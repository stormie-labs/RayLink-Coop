"""Make, check and remove a stand of the plain Anomaly build (the stand tools/stand/stand_head.py --kind anomaly runs).

  python -I tools/anomaly_stand.py make   --source INSTALL --stand DIR [--exe EXE] [--stock-configs DIR] [--refresh]
  python -I tools/anomaly_stand.py check  --stand DIR
  python -I tools/anomaly_stand.py remove --stand DIR

A plain Anomaly install needs no virtual file system, so its stand is a real folder made from the install given as
--source: the install's big archives (its db folder) are HARD LINKS to the source's files, everything else is copied
(the player's own saves, logs and screenshots under appdata stay behind). The stand then gets our Engine and Core layers
from tools/stand_hostplay.ps1 / stand_srv.ps1 -Kind anomaly (stand_head.py deploy --kind anomaly), never a G.A.M.M.A.
part. make signs the stand (stand_head.ANOMALY_SIGN): the record of where it came from and of every linked and copied
file, which check and remove read and stand_head.py requires for --kind anomaly.

The source install is only read. Nothing is written into it, deleted from it or renamed in it: a hard link is a new name
in the stand for the source's data, and no tool opens a stand file for writing (tools/mo2_stand.py _place and
replace_file delete the stand's name first and put a new file there; tools/stand_common.ps1 Write-Stand* the same), so a
stand name of a linked archive is replaced, never written through. make refuses a stand inside the source and a source
inside the stand, a stand on another volume (a link cannot cross volumes and nothing is copied instead), a junction or
symlink anywhere in the source or on the way to the stand, and an existing stand folder unless --refresh is given for a
stand it signed from the same source. After its work it reads every source file's size and time again and fails if one
changed.

make    --exe puts our engine build at bin/AnomalyCoopDX11AVX.exe (a copy). The stand scenarios read two configs as loose
        files (LOOSE_CONFIGS: the new game's options and the start kits); a plain install keeps them in its archives, so
        when the install has no loose copy, make takes them from --stock-configs (a folder of the stock configs, unpacked
        from the install's own archives) and refuses without one. appdata_a/user.ltx is the seed profile the stand
        preparation (tools/stand/auto_world.ps1 -PrepareOnly) copies: the install's appdata/user.ltx, else a short
        windowed one. --refresh: linked names the source no longer has go, a name that is no longer the source's file
        is linked again, a copied file whose source changed is copied again; files of the stand the source never had
        (our deployed layers, the scenarios' profiles) stay.
check   every linked name is still the source's own file (the same file, its size and time as recorded): no tool wrote
        through a link and nothing replaced one. Exit 1 naming each problem.
remove  deletes the stand folder: only a signed stand, one name at a time (tools/mo2_stand.py remove_file: a read-only
        source file keeps its attribute), then proves the source unchanged.
Talks to no network, starts no game.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from typing import Optional

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))           # -I leaves the script's folders out
sys.path.insert(0, str(TOOLS / "stand"))
import check_gates  # noqa: E402
import mo2_stand  # noqa: E402  (replace_file / remove_file / _place: a stand name is replaced, never written through)
import stand_head  # noqa: E402  (ANOMALY_SIGN, LAUNCHER_SIGN: the signs of the two kinds of stand)

LINKED = "db"  # the install's archives: gigabytes, never written by the game; hard links share their data
# under appdata: the player's own data, which a stand never needs
LEFT_BEHIND = ("appdata/savedgames", "appdata/logs", "appdata/screenshots")
# the configs the stand scenarios read as loose files (tools/stand_common.ps1 Invoke-GroupScenario, tools/stand/sp_smoke.ps1:
# the new game's options and the start kits), relative to gamedata/configs
LOOSE_CONFIGS = ("axr_options.ltx", "items/settings/new_game_loadouts.ltx")
SEED_PROFILE = "appdata_a/user.ltx"  # the seed tools/stand/auto_world.ps1 -PrepareOnly copies
SEED_LINES = ("rs_screenmode windowed", "vid_mode 1280x720", "g_always_active on")
EXE = "/".join(check_gates.STAND_EXE)

Snapshot = dict[str, tuple[int, int]]  # "/"-path -> (size, mtime_ns)


class Refused(Exception):
    pass


def key(path: pathlib.Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def inside(path: pathlib.Path, folder: pathlib.Path) -> bool:
    """path is folder or below it (Windows: without case)."""
    a, b = key(path), key(folder)
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def is_link(path: pathlib.Path) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


def snapshot(root: pathlib.Path) -> Snapshot:
    """Every file under root with its size and time, from the folder entries (no file is opened). A junction or symlink
    is refused: a walk through one reads another folder, and a write through one lands there."""
    out: Snapshot = {}
    todo = [(root, "")]
    while todo:
        folder, rel_dir = todo.pop()
        with os.scandir(folder) as it:
            for item in it:
                rel = f"{rel_dir}{item.name}"
                if item.is_symlink() or item.is_junction():
                    raise Refused(f"a junction or symlink in {root}: {rel}")
                if item.is_dir(follow_symlinks=False):
                    todo.append((pathlib.Path(item.path), rel + "/"))
                elif item.is_file(follow_symlinks=False):
                    st = item.stat(follow_symlinks=False)
                    out[rel] = (st.st_size, st.st_mtime_ns)
    return out


def changed(before: Snapshot, after: Snapshot) -> list[str]:
    out = [f"{rel}: gone" for rel in sorted(set(before) - set(after))]
    out += [f"{rel}: new" for rel in sorted(set(after) - set(before))]
    out += [f"{rel}: size or time changed" for rel in sorted(set(before) & set(after)) if before[rel] != after[rel]]
    return out


def read_sign(stand: pathlib.Path) -> Optional[dict]:
    path = stand / stand_head.ANOMALY_SIGN
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("kind") != "anomaly" or not isinstance(data.get("source"), str):
        raise Refused(f"{path} is not a sign this tool wrote")
    return data


def write_sign(stand: pathlib.Path, sign: dict) -> None:
    mo2_stand.replace_file(stand / stand_head.ANOMALY_SIGN,
                           (json.dumps(sign, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def existing_parent(path: pathlib.Path) -> pathlib.Path:
    cur = pathlib.Path(os.path.abspath(path))
    while not cur.exists():
        cur = cur.parent
    return cur


def refuse_pair(source: pathlib.Path, stand: pathlib.Path) -> None:
    if inside(stand, source):
        raise Refused(f"the stand {stand} is inside the source install {source}")
    if inside(source, stand):
        raise Refused(f"the source install {source} is inside the stand {stand}")


def refuse_source(source: pathlib.Path) -> None:
    for need in (LINKED, "bin", "fsgame.ltx"):
        if not (source / need).exists():
            raise Refused(f"{source} is no Anomaly install (no {need})")
    for sign in (stand_head.ANOMALY_SIGN, stand_head.LAUNCHER_SIGN):
        if (source / sign).exists():
            raise Refused(f"{source} is a stand ({sign}), not a plain install")
    if is_link(source):
        raise Refused(f"the source {source} is a junction or symlink")


def left_behind(rel: str) -> bool:
    low = rel.lower()
    return any(low == p or low.startswith(p + "/") for p in LEFT_BEHIND)


def place(src: pathlib.Path, dst: pathlib.Path, copy: bool) -> None:
    """src at dst as a new name: linked or copied (mo2_stand._place: the old name goes first, never written into)."""
    mo2_stand.refuse_link_on_path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    mo2_stand._place(str(src), dst, copy)


def same_file(a: pathlib.Path, b: pathlib.Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def make(source: pathlib.Path, stand: pathlib.Path, exe: Optional[pathlib.Path], stock_configs: Optional[pathlib.Path],
         refresh: bool) -> list[str]:
    source, stand = pathlib.Path(os.path.abspath(source)), pathlib.Path(os.path.abspath(stand))
    refuse_source(source)
    refuse_pair(source, stand)
    mo2_stand.refuse_link_on_path(stand / "x")
    old = None
    if stand.exists():
        if not refresh:
            raise Refused(f"{stand} exists: pass --refresh to bring a stand this tool made up to its source")
        old = read_sign(stand)
        if old is None:
            raise Refused(f"{stand} exists and is no stand this tool made (no {stand_head.ANOMALY_SIGN})")
        if key(pathlib.Path(old["source"])) != key(source):
            raise Refused(f"{stand} was made from {old['source']}, not from {source}")
    if os.stat(source / LINKED).st_dev != os.stat(existing_parent(stand)).st_dev:
        raise Refused(f"the stand {stand} is on another volume than {source}: its archives must be hard links, "
                      "and nothing is copied instead")
    before = snapshot(source)
    configs: dict[str, pathlib.Path] = {}
    for rel in LOOSE_CONFIGS:
        if f"gamedata/configs/{rel}" in before or (stand / "gamedata" / "configs" / rel).is_file():
            continue  # the install has it, or a former make put it on this stand
        given = stock_configs / rel if stock_configs is not None else None
        if given is None or not given.is_file():
            raise Refused(f"the install has no loose gamedata/configs/{rel} and --stock-configs gives none: the stand "
                          "scenarios read it (pass the stock configs folder unpacked from the install's archives)")
        configs[f"gamedata/configs/{rel}"] = given
    if exe is not None and not exe.is_file():
        raise Refused(f"no exe {exe}")
    linked_old = (old or {}).get("linked", {})
    copied_old = (old or {}).get("copied", {})
    sign = {"format": 1, "kind": "anomaly", "source": str(source), "linked": {}, "copied": {},
            "note": "tools/anomaly_stand.py: the stand of a plain Anomaly install (stand_head.py --kind anomaly)"}
    stand.mkdir(parents=True, exist_ok=True)
    if old is None:
        write_sign(stand, sign)  # signed before the first file: an interrupted make is refreshed, not refused
    counts = {"linked": 0, "copied": 0, "kept": 0, "removed": 0}
    for rel, (size, mtime) in sorted(before.items()):
        if left_behind(rel):
            continue
        src, dst = source / rel, stand / rel
        linked = rel.lower().startswith(LINKED + "/")
        if linked:
            if same_file(src, dst):
                counts["kept"] += 1
            else:
                place(src, dst, False)
                counts["linked"] += 1
            sign["linked"][rel] = [size, mtime]
        else:
            if dst.is_file() and copied_old.get(rel) == [size, mtime] and dst.stat().st_size == size:
                counts["kept"] += 1
            else:
                place(src, dst, True)
                counts["copied"] += 1
            sign["copied"][rel] = [size, mtime]
    # names a former make placed that the source no longer has (an archive the install dropped would still load)
    for rel in sorted((set(linked_old) | set(copied_old)) - set(sign["linked"]) - set(sign["copied"])):
        if (stand / rel).is_file():
            mo2_stand.remove_file(stand / rel)
            counts["removed"] += 1
    for rel, given in sorted(configs.items()):
        if not (stand / rel).is_file():  # the scenarios edit and restore axr_options.ltx: a refresh leaves it alone
            place(given, stand / rel, True)
            counts["copied"] += 1
    (stand / "gamedata").mkdir(exist_ok=True)
    (stand / "appdata").mkdir(exist_ok=True)
    seed = stand / SEED_PROFILE
    if not seed.is_file():
        mo2_stand.refuse_link_on_path(seed)
        seed.parent.mkdir(parents=True, exist_ok=True)
        user = source / "appdata" / "user.ltx"
        data = user.read_bytes() if user.is_file() else ("\r\n".join(SEED_LINES) + "\r\n").encode("ascii")
        mo2_stand.replace_file(seed, data)
    if exe is not None:
        place(exe, stand / EXE, True)
    write_sign(stand, sign)
    problems = changed(before, snapshot(source))
    if problems:
        raise Refused(f"the source install changed during the run ({len(problems)}): " + "; ".join(problems[:10]))
    return [f"stand={stand}", f"source={source}", f"linked={counts['linked']}", f"copied={counts['copied']}",
            f"kept={counts['kept']}", f"removed={counts['removed']}", f"source_files={len(before)}",
            "source_unchanged=yes"]


def check(stand: pathlib.Path) -> list[str]:
    stand = pathlib.Path(os.path.abspath(stand))
    sign = read_sign(stand)
    if sign is None:
        raise Refused(f"{stand} is no stand this tool made (no {stand_head.ANOMALY_SIGN})")
    source = pathlib.Path(sign["source"])
    problems = []
    for rel, (size, mtime) in sorted(sign["linked"].items()):
        src, dst = source / rel, stand / rel
        if not dst.is_file():
            problems.append(f"{rel}: gone from the stand")
        elif not same_file(src, dst):
            problems.append(f"{rel}: no longer the source's file (a tool replaced the link)")
        else:
            st = os.stat(src)
            if (st.st_size, st.st_mtime_ns) != (size, mtime):
                problems.append(f"{rel}: the source's file changed (written through the link?)")
    if problems:
        raise Refused(f"{len(problems)} linked archive(s) are not as made: " + "; ".join(problems[:10]))
    return [f"linked={len(sign['linked'])}", "anomaly_stand: links OK"]


def remove(stand: pathlib.Path) -> list[str]:
    stand = pathlib.Path(os.path.abspath(stand))
    sign = read_sign(stand)
    if sign is None:
        raise Refused(f"{stand} is no stand this tool made (no {stand_head.ANOMALY_SIGN}): nothing is removed")
    source = pathlib.Path(sign["source"])
    refuse_pair(source, stand)
    mo2_stand.refuse_link_on_path(stand / "x")
    before = snapshot(source) if source.is_dir() else {}
    files = snapshot(stand)  # refuses a junction or symlink in the stand before anything goes
    for rel in sorted(files, key=lambda r: (r == stand_head.ANOMALY_SIGN, r)):  # the sign last: a cut removal resumes
        mo2_stand.remove_file(stand / rel)
    folders = sorted((p for p in stand.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True)
    for folder in folders + [stand]:
        os.rmdir(folder)
    problems = changed(before, snapshot(source) if source.is_dir() else {})
    if problems:
        raise Refused(f"the source install changed during the removal ({len(problems)}): " + "; ".join(problems[:10]))
    return [f"removed_files={len(files)}", f"source_files={len(before)}", "source_unchanged=yes"]


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("command", choices=["make", "check", "remove"])
    ap.add_argument("--stand", required=True, help="the stand's game root")
    ap.add_argument("--source", help="make: the plain Anomaly install (only read)")
    ap.add_argument("--exe", help="make: our engine build, copied to bin/AnomalyCoopDX11AVX.exe")
    ap.add_argument("--stock-configs", help="make: the stock configs folder, for the loose configs the install lacks")
    ap.add_argument("--refresh", action="store_true", help="make: bring an existing stand of the same source up to it")
    args = ap.parse_args(argv)
    try:
        if args.command == "make":
            if not args.source:
                raise Refused("make needs --source")
            lines = make(pathlib.Path(args.source), pathlib.Path(args.stand),
                         pathlib.Path(args.exe) if args.exe else None,
                         pathlib.Path(args.stock_configs) if args.stock_configs else None, args.refresh)
        elif args.command == "check":
            lines = check(pathlib.Path(args.stand))
        else:
            lines = remove(pathlib.Path(args.stand))
    except (Refused, mo2_stand.LinkOnPath) as error:
        print(f"anomaly_stand: refused: {error}")
        return 1
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
