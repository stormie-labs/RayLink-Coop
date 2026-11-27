"""Write the provider map of a build of mods: which enabled mod of a Mod Organizer 2 instance provides each script.

  python -I tools/build_scan.py --mods <MO2>/mods --overwrite <MO2>/overwrite
      --modlist <MO2>/profiles/<profile>/modlist.txt --stock <stock Anomaly gamedata/scripts> --out tools/builds/<build>.txt
      [--check]

A mod provides the scripts directly in its gamedata/scripts folder (names compared without case, as Windows loads them,
and written in lower case). modlist.txt lists the mods from the highest priority down: "+name" is enabled, "-name"
disabled, "*name" is a game file that MO2 does not manage; anything else is not a mod. The overwrite folder is above
every mod. The first enabled mod (from the top) that has a script provides it, the same as the game sees it through MO2's
virtual folder. "stock" marks a script whose name a stock Anomaly script also has: the mod replaces that stock script.

The output is deterministic (sorted, LF, no date, no path of this machine): a rerun on the same instance gives the same
bytes, so the committed map is compared, never edited by hand. tools/check_sets.py reads it.
--check compares instead of writing and exits 1 when the committed map differs.

  python -I tools/build_scan.py --map tools/builds/<build>.txt
      --declare <the build's set>/configs/mod_system_coop_stock_<build>.ltx [--check]

--declare writes, from a provider map, the build's declaration of the stock scripts it replaces: a DLTX part of
system.ltx with section [coop_stock_replaced], one key per "stock" row (the script, its value the mod that provides it),
sorted, LF. coop_mods_core.replaces_stock reads it from ini_sys, so a joint of ours with a stock script attaches only
where the build runs the stock version. The file lies in the build's own set; a plain Anomaly install has no such
section: nothing is replaced. --check compares with the committed file.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import NamedTuple, Sequence

# -I omits the script directory and ignores PYTHONDONTWRITEBYTECODE.
if __name__ == "__main__":
    sys.dont_write_bytecode = True

OVERWRITE = "Overwrite"
DECLARE_SECTION = "coop_stock_replaced"
HEADER = (
    "# Which enabled mod of the build provides each script (the first enabled mod of the MO2 list that has the file).\n"
    "# script <name> | <mod> | new or stock (a stock Anomaly script the mod replaces) | other enabled mods that also carry it\n"
)


class ScanError(Exception):
    pass


class Provider(NamedTuple):
    script: str
    mod: str
    stock: bool
    others: tuple[str, ...]


def enabled_mods(modlist_text: str) -> list[str]:
    """Enabled mods of a profile's modlist.txt, highest priority first."""
    mods = []
    for raw in modlist_text.splitlines():
        line = raw.strip()
        if line.startswith("+") and line[1:].strip():
            mods.append(line[1:].strip())
    return mods


def child(folder: Path, name: str) -> Path | None:
    """The entry of `folder` called `name` without regard to case (MO2 mods use Gamedata, Scripts ...)."""
    if not folder.is_dir():
        return None
    exact = folder / name
    if exact.is_dir():
        return exact
    for entry in os.scandir(folder):
        if entry.is_dir() and entry.name.casefold() == name.casefold():
            return Path(entry.path)
    return None


def scripts_of(base: Path) -> set[str]:
    """Lower-case names of the scripts directly in base/gamedata/scripts."""
    gamedata = child(base, "gamedata")
    folder = child(gamedata, "scripts") if gamedata else None
    if folder is None:
        return set()
    return {entry.name[:-len(".script")].casefold() for entry in os.scandir(folder)
            if entry.is_file() and entry.name.casefold().endswith(".script")}


def scan(mods: Path, overwrite: Path | None, modlist_text: str, stock: Path) -> list[Provider]:
    if not mods.is_dir():
        raise ScanError(f"missing mods folder: {mods}")
    if not stock.is_dir():
        raise ScanError(f"missing stock scripts folder: {stock}")
    stock_names = {entry.name[:-len(".script")].casefold() for entry in os.scandir(stock)
                   if entry.is_file() and entry.name.casefold().endswith(".script")}
    layers: list[tuple[str, set[str]]] = []
    if overwrite is not None:
        layers.append((OVERWRITE, scripts_of(overwrite)))
    for name in enabled_mods(modlist_text):
        folder = mods / name
        # an enabled entry without a folder (a separator MO2 lists, a mod deleted by hand) carries nothing
        layers.append((name, scripts_of(folder) if folder.is_dir() else set()))
    carriers: dict[str, list[str]] = {}
    for mod, scripts in layers:
        for script in scripts:
            carriers.setdefault(script, []).append(mod)
    return [Provider(script, mods_[0], script in stock_names, tuple(mods_[1:]))
            for script, mods_ in sorted(carriers.items())]


def render(providers: Sequence[Provider]) -> str:
    rows = [f"script {p.script} | {p.mod} | {'stock' if p.stock else 'new'} | {'; '.join(p.others)}\n"
            for p in providers]
    return HEADER + "".join(rows)


def parse_map(text: str) -> list[Provider]:
    """The rows of a provider map that render() wrote."""
    providers = []
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if not line or line.startswith("#"):
            continue
        cells = line.split(" | ")
        if len(cells) != 4 or not cells[0].startswith("script ") or cells[2] not in ("new", "stock"):
            raise ScanError(f"provider map line {number} is not a row: {line!r}")
        others = tuple(m for m in cells[3].split("; ") if m)
        providers.append(Provider(cells[0][len("script "):], cells[1], cells[2] == "stock", others))
    return providers


def render_declaration(providers: Sequence[Provider], map_name: str) -> str:
    # ";" starts an ltx comment: a mod name never cuts its own value short
    rows = [f"{p.script} = {p.mod.replace(';', ',')}\n" for p in sorted(providers) if p.stock]
    return (
        f"; Generated by tools/build_scan.py --declare from the provider map {map_name}: do not edit, scan the build again.\n"
        "; The stock Anomaly scripts this build replaces with a mod's version (coop_mods_core.replaces_stock): a joint of ours\n"
        "; with one of them does not attach in this build. <stock script> = <the mod that provides it>\n"
        f"[{DECLARE_SECTION}]\n" + "".join(rows)
    )


def compare_or_write(out: Path, text: str, check: bool, what: str) -> int:
    if check:
        # a checkout with core.autocrlf carries the same file with CRLF
        have = out.read_bytes().decode("utf-8").replace("\r\n", "\n") if out.is_file() else None
        if have != text:
            print(f"build_scan: {out} differs from {what}")
            return 1
        print(f"build_scan: {out} matches {what}")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as output:
        output.write(text)
    return 0


def declare(map_path: Path, out: Path, check: bool) -> int:
    if not map_path.is_file():
        raise ScanError(f"missing provider map: {map_path}")
    providers = parse_map(map_path.read_bytes().decode("utf-8-sig"))
    text = render_declaration(providers, map_path.name)
    replaced = sum(p.stock for p in providers)
    if check:
        return compare_or_write(out, text, True, f"the provider map {map_path.name} ({replaced} stock scripts replaced)")
    compare_or_write(out, text, False, "")
    print(f"build_scan: {replaced} stock scripts replaced by {map_path.name} -> {out}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--mods", type=Path, help="the instance's mods folder")
    parser.add_argument("--overwrite", type=Path, help="the instance's overwrite folder (above every mod)")
    parser.add_argument("--modlist", type=Path, help="a profile's modlist.txt")
    parser.add_argument("--stock", type=Path, help="stock Anomaly gamedata/scripts")
    parser.add_argument("--out", type=Path, help="the provider map to write (tools/builds/<build>.txt)")
    parser.add_argument("--map", type=Path, help="with --declare: the provider map to read")
    parser.add_argument("--declare", type=Path,
                        help="write the build's declaration of the stock scripts it replaces, from --map")
    parser.add_argument("--check", action="store_true", help="compare with --out (or --declare) instead of writing it")
    args = parser.parse_args(argv)
    if args.declare is not None:
        if args.map is None:
            parser.error("--declare needs --map")
        try:
            return declare(args.map, args.declare, args.check)
        except (OSError, UnicodeError, ScanError) as error:
            print(f"build_scan: {error}")
            return 1
    missing = [f"--{name}" for name in ("mods", "modlist", "stock", "out") if getattr(args, name) is None]
    if missing:
        parser.error("the scan needs " + ", ".join(missing))
    try:
        if not args.modlist.is_file():
            raise ScanError(f"missing modlist.txt: {args.modlist}")
        if args.overwrite is not None and not args.overwrite.is_dir():
            raise ScanError(f"missing overwrite folder: {args.overwrite}")
        modlist = args.modlist.read_bytes().decode("utf-8-sig")
        providers = scan(args.mods, args.overwrite, modlist, args.stock)
        text = render(providers)
        if args.check:
            # a checkout with core.autocrlf carries the same map with CRLF
            have = args.out.read_bytes().decode("utf-8").replace("\r\n", "\n") if args.out.is_file() else None
            if have != text:
                print(f"build_scan: {args.out} differs from the instance ({len(providers)} scripts scanned)")
                return 1
            print(f"build_scan: {args.out} matches the instance ({len(providers)} scripts)")
            return 0
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as output:
            output.write(text)
    except (OSError, UnicodeError, ScanError) as error:
        print(f"build_scan: {error}")
        return 1
    providing = len({p.mod for p in providers})
    replaced = sum(p.stock for p in providers)
    print(f"build_scan: {len(providers)} scripts from {providing} mods ({replaced} replace a stock script) -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
