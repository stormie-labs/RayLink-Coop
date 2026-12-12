"""Prepare the local GAMMA reference for the inventory stand without copying shared assets."""

import argparse
import hashlib
import json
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


def fs_template(path: Path, profile: str = "appdata", *, explicit_fs_root: bool = False) -> None:
    if profile not in {"appdata", "appdata_server", "appdata_t"}:
        raise ValueError("unexpected disposable appdata profile")
    aliases: dict[str, tuple[str, ...]] = {"$fs_root$": ()}
    profile_aliases = {
        "$app_data_root$": ("$fs_root$", profile + "\\"),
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
        if explicit_fs_root and name in {"$logs$", "$game_saves$"} and line[:1].isspace():
            raise ValueError(f"{name} must start in the first column on line {number}")
        fields = [field.strip() for field in raw.split("|")]
        if explicit_fs_root and name == "$app_data_root$" and len(fields) != 4:
            raise ValueError(f"{name} must have exactly four fields on line {number}")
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
        "$app_data_root$": (profile,), "$logs$": (profile, "logs"),
        "$game_saves$": (profile, "savedgames"), "$game_data$": ("gamedata",),
        "$game_config$": ("gamedata", "configs"), "$game_scripts$": ("gamedata", "scripts"),
    }
    for alias, location in required.items():
        if aliases.get(alias) != location:
            raise ValueError(f"unexpected local path for {alias}")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_server_lua(root: Path, probe: Path) -> None:
    inputs = json.loads((root / "server_travel.inputs.json").read_bytes())
    report_path = root / "server_travel.lua.json"
    if sha256(report_path) != inputs.get(report_path.name):
        raise ValueError("Server travel Lua report hash mismatch")
    report = json.loads(report_path.read_bytes())
    probe_hash = inputs.get("probe_sha256")
    if (not plain(probe) or sha256(probe) != probe_hash
            or report["runtime_probe"]["source_sha256"] != probe_hash):
        raise ValueError("Server travel probe hash mismatch")
    targets = inputs.get("resource_junctions")
    if not isinstance(targets, dict) or targets.keys() != {path.as_posix() for path in LINKS}:
        raise ValueError("Server travel resource junction set differs from preparation")
    for relative in LINKS:
        link = root / relative
        target = Path(targets[relative.as_posix()])
        if (not target.is_absolute() or not target.is_dir() or target.resolve(strict=True) != target
                or not link.is_junction() or link.resolve(strict=True) != target):
            raise ValueError(f"Server travel resource junction target mismatch: {relative}")
    files = report["files"]
    mode = "gamedata/scripts/coop_mode.script"
    if mode not in {name.casefold() for name in files}:
        raise ValueError(f"Server travel Lua file set lacks {mode}")
    actual = {}
    for folder, dirs, names in os.walk(root / "gamedata", onerror=fail_walk):
        parent = Path(folder)
        for name in dirs[:]:
            child = parent / name
            if child.relative_to(root) in LINKS or name.casefold() in SKIP_DIRS:
                dirs.remove(name)
            elif not plain(child):
                raise ValueError(f"redirected Server Lua folder: {child}")
        for name in names:
            path = parent / name
            if path.suffix.casefold() in {".lua", ".script"}:
                actual[path.relative_to(root).as_posix()] = path
    if actual.keys() != files.keys():
        raise ValueError("Server travel Lua file set differs from preparation")
    for name, path in actual.items():
        if not plain(path) or sha256(path) != files[name]["sha256"]:
            raise ValueError(f"Server travel Lua file hash mismatch: {name}")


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
