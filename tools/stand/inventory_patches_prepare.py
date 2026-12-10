"""Prepare the local GAMMA reference for the inventory stand without copying shared assets."""

import argparse
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

TEMP = Path(__file__).resolve().parents[2] / "temp"
LINKS = frozenset(Path(name) for name in (
    "db", "gamedata/anims", "gamedata/db", "gamedata/levels",
    "gamedata/meshes", "gamedata/Sounds", "gamedata/textures",
))
SKIP_DIRS = {"savedgames", "logs", "screenshots", "raylink"}
SKIP_FILES = {"coop_player.key"}
SEED = Path("appdata/user.ltx")


def plain(path: Path) -> bool:
    return not path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def local_destination(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    if path == TEMP or not path.is_relative_to(TEMP):
        raise ValueError("destination must be below repository temp")
    cursor = path
    while cursor != cursor.parent:
        if os.path.lexists(cursor) and not plain(cursor):
            raise ValueError("destination path traverses a reparse point")
        cursor = cursor.parent
    return path


def fail_walk(error: OSError) -> None:
    raise error


def local_files(root: Path, resources: Path) -> list[Path]:
    if not root.is_dir() or root.resolve(strict=True) != root:
        raise ValueError("stand root is unavailable or redirected")
    files, links = [], set()
    for folder, dirs, names in os.walk(root, onerror=fail_walk):
        source = Path(folder)
        for name in dirs[:]:
            path = source / name
            relative = path.relative_to(root)
            if relative in LINKS:
                target = resources / relative
                if (not path.is_junction() or not target.is_dir() or
                        target.resolve(strict=True) != target or path.resolve(strict=True) != target):
                    raise ValueError(f"untrusted resource junction: {relative}")
                links.add(relative)
                dirs.remove(name)
            elif not plain(path):
                raise ValueError("unexpected directory reparse point")
            elif name.casefold() in SKIP_DIRS:
                dirs.remove(name)
        for name in names:
            path = source / name
            if not plain(path) or not path.is_file():
                raise ValueError("unexpected redirected or non-regular file")
            files.append(path.relative_to(root))
    if links != LINKS:
        raise ValueError("missing trusted resource junction")
    return files


def valid_windows_component(name: str) -> bool:
    # DOS device names are reserved even with an extension, including NUL .txt.
    stem = name.partition(".")[0].rstrip(" ").upper()
    return (
        re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_. -]*", name) is not None
        and not name.endswith((".", " "))
        and stem not in {"CON", "PRN", "AUX", "NUL"}
        and re.fullmatch(r"(?:COM|LPT)[1-9]", stem) is None
    )


def fs_template(path: Path) -> None:
    aliases: dict[str, tuple[str, ...]] = {"$fs_root$": ()}
    profile_aliases = {
        "$app_data_root$": ("$fs_root$", "appdata\\"),
        "$logs$": ("$app_data_root$", "logs\\"),
        "$game_saves$": ("$app_data_root$", "savedgames\\"),
        "$screenshots$": ("$app_data_root$", "screenshots\\"),
        "$downloads$": ("$app_data_root$", ""),
        "$mcmlogs$": ("$logs$", "mcm\\"),
    }
    for number, line in enumerate(path.read_text(encoding="cp1251").splitlines(), 1):
        content = line.strip()
        if not content or content.startswith(";"):
            continue
        name, _, raw = content.partition("=")
        name = name.strip().casefold()
        fields = [field.strip() for field in raw.split("|")]
        if not re.fullmatch(r"\$[a-z0-9_]+\$", name) or name in aliases or not 3 <= len(fields) <= 6:
            raise ValueError(f"invalid or duplicate filesystem alias on line {number}")
        recurse, notify, root, add, extensions, caption = fields + [""] * (6 - len(fields))
        root = root.casefold()
        if recurse.casefold() not in {"true", "false"} or notify.casefold() not in {"true", "false"}:
            raise ValueError(f"invalid filesystem flags on line {number}")
        if name in profile_aliases and (root, add.casefold()) != profile_aliases[name]:
            raise ValueError(f"unexpected direct profile mapping on line {number}")
        if root not in aliases:
            raise ValueError(f"filesystem root must be an earlier local alias on line {number}")

        # The engine uses Windows path semantics, including stripping trailing dots/spaces.
        parts = re.split(r"[/\\]", add[:-1] if add.endswith(("/", "\\")) else add) if add else []
        if not all(valid_windows_component(part) for part in parts):
            raise ValueError(f"invalid or escaping filesystem subpath on line {number}")
        if extensions and not re.fullmatch(r"\*\.[a-zA-Z0-9_]+(?:;\*\.[a-zA-Z0-9_]+)*", extensions):
            raise ValueError(f"invalid filesystem extension list on line {number}")
        if any(not char.isprintable() or char == "=" for char in caption):
            raise ValueError(f"invalid filesystem caption on line {number}")
        aliases[name] = aliases[root] + tuple(part.casefold() for part in parts)

    required = {
        "$app_data_root$": ("appdata",), "$logs$": ("appdata", "logs"),
        "$game_saves$": ("appdata", "savedgames"), "$game_data$": ("gamedata",),
        "$game_config$": ("gamedata", "configs"), "$game_scripts$": ("gamedata", "scripts"),
    }
    for alias, location in required.items():
        if aliases.get(alias) != location:
            raise ValueError(f"unexpected local path for {alias}")


def template_name(name: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+\.ltx", name) or not valid_windows_component(name):
        raise ValueError("filesystem template must be a local .ltx filename")
    return Path(name)


def check_prepared(root: Path, reference: Path, resources: Path, template: str) -> None:
    files = local_files(root, resources)
    reference_fs = reference / template_name(template)
    if not plain(reference_fs) or reference_fs.resolve(strict=True) != reference_fs:
        raise ValueError("reference template is redirected")
    if any((root / "appdata" / name).exists() for name in SKIP_DIRS | SKIP_FILES):
        raise ValueError("seed appdata contains old runtime state")
    if any(file.name.casefold() in SKIP_FILES or file.suffix.casefold() in {".scop", ".scoc"} for file in files):
        raise ValueError("prepared stand contains a key or save")
    if SEED not in files or Path("fsgame.ltx") not in files or not (root / "bin").is_dir():
        raise ValueError("prepared stand is missing the local seed, fsgame or binary directory")
    fs_template(root / "fsgame.ltx")
    if (root / "fsgame.ltx").read_bytes() != reference_fs.read_bytes():
        raise ValueError("prepared filesystem aliases differ from the trusted template")
    if (root / "inventory_patches.started").exists():
        raise ValueError("prepared stand has already been used")
    if any((root / f"appdata_inventory_{case}").exists() or (root / f"fsgame_inventory_{case}.ltx").exists()
           for case in ("empty", "same", "mixed")):
        raise ValueError("prepared stand has already been used")


def junction(destination: Path, target: Path) -> None:
    env = os.environ | {"INVENTORY_STAND_LINK": str(destination), "INVENTORY_STAND_TARGET": str(target)}
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                    "-Path $env:INVENTORY_STAND_LINK -Target $env:INVENTORY_STAND_TARGET | Out-Null"],
                   env=env, check=True)


def prepare(destination: Path, reference: Path, resources: Path, template: str, *, plan: bool) -> None:
    if os.path.lexists(destination):
        raise ValueError("destination already exists; choose a fresh name")
    files = local_files(reference, resources)
    reference_fs = template_name(template)
    if SEED not in files or reference_fs not in files:
        raise ValueError("GAMMA reference lacks a local seed or filesystem template")
    fs_template(reference / reference_fs)
    if plan:
        print(f"Verified {len(LINKS)} trusted resource junctions; destination is untouched")
        return
    destination.mkdir()
    (destination / "bin").mkdir()
    for file in files:
        kind = file.parts[0].casefold()
        copy = file == SEED or file == reference_fs or (
            kind == "bin" and file.suffix.casefold() == ".dll"
        ) or (kind == "gamedata" and not file.name.casefold().startswith("coop_zz_"))
        if not copy or file.name.casefold() in SKIP_FILES or file.suffix.casefold() in {".scop", ".scoc"}:
            continue
        target = destination / ("fsgame.ltx" if file == reference_fs else file)
        target.parent.mkdir(parents=True, exist_ok=True)
        with (reference / file).open("rb") as source, target.open("xb") as output:
            shutil.copyfileobj(source, output)
    for link in sorted(LINKS):
        (destination / link).parent.mkdir(parents=True, exist_ok=True)
        junction(destination / link, resources / link)
    check_prepared(destination, reference, resources, template)
    print(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--fs-template", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        destination = local_destination(args.destination)
        reference = Path(os.path.abspath(args.reference))
        resources = Path(os.path.abspath(args.resources))
        if args.check:
            check_prepared(destination, reference, resources, args.fs_template)
        else:
            prepare(destination, reference, resources, args.fs_template, plan=args.plan)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"Inventory stand: {error}\n")


if __name__ == "__main__":
    main()
