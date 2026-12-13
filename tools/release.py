"""One versioned release tool for both channels (replaces the per-build copies temp/b56/release.py, prepare_release.py,
audit_package.py and temp/dev-42.1/{verify,publish,finish}.py).

  python -I tools/release.py --channel dev --build 57 prepare
  python -I tools/release.py --channel dev --build 57 verify [--since dev-42.1 [--since-override]] [--stand DIR] [--exe PATH]
  python -I tools/release.py --channel dev --build 57 draft   [--dry-run]
  python -I tools/release.py --channel dev --build 57 publish [--dry-run]
  python -I tools/release.py --channel stable --build 57 stable-release [--stand DIR] [--exe PATH] [--launcher-root PATH]

Channels (the owner's words: a new build goes to Dev first, to Stable only on a separate word; every build ships only on
the owner's word for that build, CLAUDE.md):
  stable  tag b<N>, version 0.<N>.0, asset anomaly-coop-0.<N>.0.zip; main of both public repositories moves to the
          release; the release becomes "latest". Only a project commit that went out as dev-<N> (or dev-<N>.x) first
  dev     tag dev-<N>, version 0.<N>.0-dev (dev-42.1: 0.42.1-dev), asset anomaly-coop-<version>.zip; a GitHub prerelease;
          dev advances with the immutable tag, main stays; Stable's "latest" must stay where it was (compared with
          the one draft saved, before and after the edit). The launcher picks Dev as the newest published prerelease
          whose tag starts with "dev-".

prepare  makes the work folder temp/<tag>/ with release.json (names, tags, titles) and empty notes files to write.
verify   gates from the last release tag of the channel (the newest local b* or dev-* tag by build number; another
         --since only with --since-override, only an ancestor of that tag (it widens the range, never narrows it), and
         printed and recorded): `tools/check_gates.py <since>..HEAD --release --layers` with the exe being released,
         one process and one model: tools/check_layers.py passes on the tree, then the release rule (review 3): both
         stand marks and tests.ok of both HEADs whatever the changed files' layers (the stand marks name both HEADs,
         that exe and the stand's own folder), and the exe is engine-ci's build of engine HEAD (check_gates.exe_source);
         then both working trees clean (no tracked change; no untracked product file), the exact numbered exe stamp at
         or above the minimum declared in package.ps1, the package
         (entries, layers byte for byte with the working files AND with HEAD's blobs: only committed files ship;
         release.txt, fomod version, raylink_parts.txt as parts_text yields it), the public diff free of secret-like
         text, the notes free of the lines the owner forbade. Writes temp/<tag>/verified.json with the notes' SHA-256.
         Talks to no network. The exe is copied into temp/<tag>/ first: the gate, the label, the hash, the package
         comparison and draft's upload all use that one copy, and verify refuses when it changed while verify ran
         (review 6, residual a).
draft    (GitHub) refuses unless verified.json is of this tag and channel, both HEADs are the verified ones, the notes
         are the verified ones, the --since tag is the last published release of the channel on GitHub (an override:
         an ancestor of it) (stable: and dev-<N> is published on the same project commit); then pushes the tag (and
         dev for Dev or main for Stable), creates draft
         releases with one asset each and checks them, and saves where Stable's "latest" points.
publish  (GitHub) refuses unless the same holds and both drafts are still drafts of this channel with the verified
         digests (dev: prereleases, and Stable's latest is still the one draft saved); undrafts them, checks "latest"
         again and tags the release in the local repositories (the next verify starts there).
draft and publish need `gh` signed in; --dry-run prints the commands and runs only local git reads. No token is read,
stored or printed by this tool (gh keeps its own); any text it prints passes through scrub().
stable-release runs verify, checks GitHub authentication, drafts and publishes. With --launcher-root it also builds
the launcher from that checkout and pushes its source to the private launcher repository.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from typing import Callable, Iterable, NamedTuple, Optional, Sequence

# -I omits the script directory
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_sets  # noqa: E402  (its parse_sets is the one reader of tools/sets.txt)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ORG = "stormie-labs"
COOP_REPO, ENGINE_REPO = "RayLink-Coop", "RayLink-Engine"
LAUNCHER_REPO, LAUNCHER_SOURCE_REPO = "RayLink-Launcher", "RayLink-Launcher-Source"
EXE_NAME = "AnomalyCoopDX11AVX.exe"
DX12_NAME = "AnomalyCoopDX12AVX.exe"
PROTOCOL_HEADER = ROOT / "engine" / "src" / "xrCoop" / "coop_protocol.h"
SECRET_PATTERNS = [rb"gh[pousr]_[A-Za-z0-9]{30,}", rb"github_pat_[A-Za-z0-9_]{40,}",
                   rb"sk-(?:proj-)?[A-Za-z0-9_-]{40,}", rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"]


class Part(NamedTuple):
    """One part of the package: one MO2 mod."""
    folder: str       # its folder in the package, the name of the MO2 mod
    source: str       # the project folder its gamedata/ is staged from and compared with
    readme: str = ""  # a file of packaging/ it carries beside its gamedata/
    note: str = ""    # what anomaly-coop-release.txt says of it after its name


ENGINE_PART, CORE_PART = "Anomaly Coop - Engine", "Anomaly Coop - Core"
# The parts of the package, in the order its release text names them: the one map of the parts and the project folders
# they come from. tools/package.ps1 stages what it lists (print_layout), parts_text gives each part its builds, verify
# compares each part's gamedata/ with its project folder, so a new build set's part is one row here.
PARTS = (
    # the engine build's scripts and configs (it knows no mod and goes into every build, MOD-1); lowest priority in
    # MO2, covering only the modded exes of the game folder; it also carries bin/EXE_NAME
    Part(ENGINE_PART, "engine/gamedata"),
    # our mod, highest priority; it also carries PARTS_FILE
    Part(CORE_PART, "gamedata"),
    # the G.A.M.M.A. build set (patches for G.A.M.M.A. mods), right above Core
    Part("Anomaly Coop - GAMMA", "gamedata_gamma", readme="readme_gamma.txt", note="G.A.M.M.A. only"),
)
# raylink_parts.txt tells the launcher which part goes into which build: it installs the "*" parts and the parts of the
# chosen build, never another build's part. parts_text is the one writer of that text, from the declaration of the sets
# beside this tool: tools/package.ps1 runs write_parts on its stage, verify compares the archive's file with parts_text.
PARTS_FILE = f"{CORE_PART}/raylink_parts.txt"
PARTS_HEADER = ("; written by tools/package.ps1 from tools/sets.txt: which part of this package goes into which build of "
                "the game")
INSTALLER_DIR = "fomod"
SETS = pathlib.Path(__file__).with_name("sets.txt")
NOTES = ("notes-coop.md", "notes-engine.md")
TAG_RX = {"dev": re.compile(r"dev-(\d+)(?:\.(\d+))?"), "stable": re.compile(r"b(\d+)(?:\.(\d+))?(?:-r(\d+))?")}

# The owner's rules for the public release text (2026-11-07 and later): no line about checks or about what was not seen in
# the game ("Проверки: ... В самой игре ещё не проверялось"), nothing internal about tests, no slogans. Each line is read
# without its markdown first (`**Проверки:**`, `## Проверки`, `> Проверки: ok`, `- Проверки` are the same line).
NOTES_FORBIDDEN = [
    (re.compile(r"^(?:Провер\w*|Протестир\w*|Оттестир\w*|Тест\w*|Checks?|Checked|Tests?|Tested|Testing|Verified|"
                r"Verification)\b", re.I), "a line about checks"),
    (re.compile(r"не\s+проверял|не\s+проверен|ещё\s+не\s+проверял|еще\s+не\s+проверял|игров\w*\s+прогон|в\s+самой\s+игре|"
                r"пока\s+не\s+(?:смотрел|проверял|видел|запускал|пробовал)|в\s+живой\s+игре|\bна\s+стенде\b|"
                r"not\s+(?:yet\s+)?(?:tested|checked|verified)|\bon\s+the\s+stand\b", re.I),
     "what was or was not checked in the game"),
    (re.compile(r"целев\w+\s+проверк|юнит|unit[- ]?test|pytest|\bLua\s+\d|\bC\+\+\s+\d|\b\d+\s*/\s*\d+\s+(тест|проверок|checks)|"
                r"\b\d+\s+из\s+\d+\b|прошл\w+\s+\d+|прогна\w*\s+(?:\d|тест|провер)|\b\d+\s+(?:тест\w*|проверок|проверк\w*|checks?|tests?)\b",
                re.I), "test numbers"),
    (re.compile(r"!(?=\s|$)"), "a slogan (an exclamation)"),
    (re.compile(r"приятной игры|удачи в зоне|ещё лучше|еще лучше|лучше, чем когда-либо|встречайте|долгожданн|"
                r"enjoy|have fun|stay tuned|game[- ]changer|\U0001F389|\U0001F680|\U0001F525", re.I), "a slogan"),
    (re.compile(r"Это выпуск для проверки игроками", re.I), "a slogan"),
]
MARKDOWN_LEAD = re.compile(r"^(?:[\s>#*_+\-]|\d+[.)]\s)+")
MARKDOWN_INLINE = re.compile(r"[*_`~]+")

_SECRET_TEXT = re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|[0-9a-fA-F]{32,}")
_URL_CREDENTIALS = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]*://)[^/\s@]+@")


def scrub(text: str) -> str:
    """Text safe to print: tokens, credentials inside URLs (https://user:secret@host) and any 32+ hex string hidden."""
    return _SECRET_TEXT.sub("<hidden>", _URL_CREDENTIALS.sub(r"\1<hidden>@", text))


class Refused(Exception):
    pass


# ---- names -------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Names:
    channel: str
    build: str            # "57" or "42.1"
    tag: str              # b57 / dev-57
    version: str          # 0.57.0 / 0.57.0-dev
    asset: str            # anomaly-coop-<version>.zip
    exe_asset: str
    exe_labels: tuple[str, ...]
    prerelease: bool
    moves_main: bool
    coop_title: str
    engine_title: str
    work: str             # temp/<tag>


def names_for(channel: str, build: str, title: Optional[str] = None) -> Names:
    if channel not in ("stable", "dev"):
        raise Refused(f"unknown channel {channel!r}: stable or dev")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,2})?", build):
        raise Refused(f"build {build!r}: a number like 57 or 42.1")
    major, _, minor = build.partition(".")
    version = f"0.{int(major)}.{int(minor or 0)}"
    if channel == "dev":
        tag, version = f"dev-{build}", version + "-dev"
        labels = (f"RayLink Engine b{major}",)
        coop_title = f"Dev {build}" + (f" — {title}" if title else "")
        engine_title = f"RayLink Engine — Dev {build}"
    else:
        if minor:
            raise Refused("a Stable build is a whole number (b57)")
        tag = f"b{build}"
        labels = (f"RayLink Engine b{build}",)
        coop_title = f"Сборка {build}" + (f" — {title}" if title else "")
        engine_title = f"RayLink Engine — сборка {build}"
    return Names(channel, build, tag, version, f"anomaly-coop-{version}.zip", EXE_NAME, labels, channel == "dev",
                 channel == "stable", coop_title, engine_title, f"temp/{tag}")


# ---- release tags --------------------------------------------------------------------------------------------------------

def tag_key(channel: str, tag: str) -> Optional[tuple[int, ...]]:
    m = TAG_RX[channel].fullmatch(tag)
    return tuple(int(g or 0) for g in m.groups()) if m else None


def last_release_tag(tags: Sequence[str], channel: str, exclude: str) -> Optional[str]:
    """The newest release tag of the channel by build number (b56 > b42 > b41.9; dev-57 > dev-42.1)."""
    ranked = [(tag_key(channel, t), t) for t in tags if t != exclude and tag_key(channel, t) is not None]
    return max(ranked)[1] if ranked else None


def remote_tags(run: Runner, root: pathlib.Path, repo: str) -> dict[str, str]:
    """tag -> commit of the public repository (git ls-remote; an annotated tag by its peeled commit)."""
    out: dict[str, str] = {}
    for line in must(run, ["git", "ls-remote", "--tags", f"https://github.com/{ORG}/{repo}.git"], root).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].startswith("refs/tags/"):
            name = parts[1][len("refs/tags/"):]
            if name.endswith("^{}"):
                out[name[:-3]] = parts[0]
            else:
                out.setdefault(name, parts[0])
    return out


def dev_tags_of(n: Names, tags: Sequence[str]) -> list[str]:
    """dev-<N> and dev-<N>.x of a Stable build N."""
    return [t for t in tags if re.fullmatch(rf"dev-{re.escape(n.build)}(?:\.\d+)?", t)]


# ---- notes ---------------------------------------------------------------------------------------------------------------

def notes_problems(text: str) -> list[str]:
    """Why a release text may not go public (empty: it may)."""
    problems = []
    if not text.strip():
        return ["the notes are empty"]
    for number, line in enumerate(text.splitlines(), 1):
        plain = MARKDOWN_INLINE.sub("", MARKDOWN_LEAD.sub("", line)).strip()
        for rx, why in NOTES_FORBIDDEN:
            if rx.search(plain) or rx.search(line):
                problems.append(f"line {number}: {why}: {line.strip()[:120]}")
                break
    if _SECRET_TEXT.search(text) and re.search(r"gh[pousr]_|github_pat_", text):
        problems.append("a token-like string")
    return problems


def notes_digests(work: pathlib.Path) -> dict[str, str]:
    return {name: sha256((work / name).read_bytes()) for name in NOTES if (work / name).is_file()}


def check_notes(n: Names, work: pathlib.Path, verified: dict) -> None:
    """The notes are the ones verify passed (byte for byte) and still pass the rules."""
    wanted = verified.get("notes_sha256") or {}
    for name in NOTES:
        path = work / name
        if not path.is_file():
            raise Refused(f"{n.work}/{name} missing")
        if name not in wanted:
            raise Refused(f"verified.json holds no SHA-256 of {name}: run verify again")
        if sha256(path.read_bytes()) != wanted[name]:
            raise Refused(f"{n.work}/{name} changed after verify: run verify again")
        problems = notes_problems(path.read_text(encoding="utf-8"))
        if problems:
            raise Refused(f"{n.work}/{name}: " + "; ".join(problems))


# ---- running things ----------------------------------------------------------------------------------------------------

Runner = Callable[[list[str], pathlib.Path], subprocess.CompletedProcess]


def default_runner(args: list[str], cwd: pathlib.Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, GH_HOST="github.com") if args[0] == "gh" else None
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def must(run: Runner, args: list[str], cwd: pathlib.Path) -> str:
    done = run(args, cwd)
    if done.returncode != 0:
        raise Refused(f"{args[0]} {' '.join(args[1:3])}... failed ({done.returncode}): "
                      f"{scrub((done.stdout or '')[-600:] + (done.stderr or '')[-600:])}")
    return (done.stdout or "").strip()


# ---- verify ------------------------------------------------------------------------------------------------------------

OWNER_WAIVER = re.compile(r"^[РR]\d{1,3}$")
WAIVED_LINE = re.compile(r"missing|does not count|stale|FAIL|refused", re.I)


def check_waiver(root: pathlib.Path, waiver: str) -> None:
    """An owner's waiver names a decision row of TZ.md (`| R24 | ...`): the owner's words, in the project's own record."""
    if not OWNER_WAIVER.match(waiver):
        raise Refused(f"--owner-waiver {waiver!r}: the waiver is a decision row of TZ.md, like Р24")
    tz = root / "TZ.md"
    rows = tz.read_text(encoding="utf-8").splitlines() if tz.is_file() else []
    if not any(line.startswith(f"| {waiver} |") for line in rows):
        raise Refused(f"--owner-waiver {waiver}: no row {waiver} in TZ.md (the owner's decision is recorded there first)")


def gate_checks(run: Runner, root: pathlib.Path, since: str, exe: pathlib.Path,
                waiver: Optional[str] = None, *, stand: Optional[pathlib.Path] = None) -> tuple[list[str], str]:
    """check_layers and check_gates, first, in one process (check_gates --layers builds the layer model once and runs
    check_layers on it before the gate; exit 3: the layer check failed): the lines to show, and what an owner's waiver
    waived. Raises Refused when either fails. --release: the release rule (both stand marks and tests.ok whatever the
    files' layers) and the exe built from engine HEAD.
    An owner's waiver (TZ.md R24, 2026-11-21: Dev 57 after a stand round whose marks did not match HEAD) waives the
    marks only: the layers still decide, and the exe must still be engine-ci's build of engine HEAD (--exe-source)."""
    if stand is None:
        import check_gates
        stand = check_gates.DEFAULT_STAND
    gates = run([sys.executable, "-I", str(root / "tools" / "check_gates.py"), f"{since}..HEAD", "--release", "--layers",
                 "--root", str(root), "--stand", str(stand), "--exe", str(exe)], root)
    out = gates.stdout or ""
    layer_lines = [l for l in out.splitlines() if l.startswith("check_layers:")]
    shown = [scrub(layer_lines[-1])] if layer_lines else []
    if gates.returncode == 3:
        raise Refused("check_layers failed: " + scrub(out[-1500:]))
    shown += [scrub(l) for l in out.splitlines()
              if l.startswith("gates: required") or (l.startswith("gates:") and "ok" in l.lower())]
    if gates.returncode != 0:
        if not waiver:
            raise Refused("check_gates refused (stand marks temp/gates/*.ok or tests.ok missing or stale, the exe not "
                          "engine-ci's build of engine HEAD, or a commit to split): " + scrub(out[-1500:]))
        source = run([sys.executable, "-I", str(root / "tools" / "check_gates.py"), "--exe-source", "--exe", str(exe)], root)
        if source.returncode != 0:
            raise Refused(f"--owner-waiver {waiver} waives the stand and tests marks only, and the exe is not engine-ci's "
                          "build of engine HEAD: " + scrub((source.stdout or "")[-800:]))
        # what refused, not the range's file list (b57: 150 KB of it went into one printed line)
        waived = "\n".join(scrub(l) for l in out.splitlines()
                           if l.startswith("gates:") and WAIVED_LINE.search(l) and "required" not in l)
        shown.append(f"gates: WAIVED by the owner (TZ.md {waiver}): " + "; ".join(waived.splitlines()))
        return shown, waived
    return shown, ""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def protocol_version(root: pathlib.Path) -> Optional[int]:
    path = root / "engine" / "src" / "xrCoop" / "coop_protocol.h"
    if not path.is_file():
        return None
    m = re.search(r"kProtocolVersion\s*=\s*(\d+)", path.read_text(encoding="utf-8", errors="replace"))
    return int(m.group(1)) if m else None


def check_exe_stamp(n: Names, data: bytes) -> None:
    stamps = set(re.findall(rb"RayLink Engine (b[1-9][0-9]*|dev)\x00", data))
    if len(stamps) > 1:
        raise Refused("the exe names more than one RayLink Engine build")
    stamp = next(iter(stamps), b"").decode("ascii")
    if f"RayLink Engine {stamp}" not in n.exe_labels:
        raise Refused(f"the exe carries none of the labels {n.exe_labels}")
    packager = pathlib.Path(__file__).with_name("package.ps1")
    floor = re.search(r"^\$MinimumEngineBuild = ([1-9][0-9]*)$", packager.read_text(encoding="utf-8-sig"), re.M)
    if floor is None:
        raise Refused("tools/package.ps1 must declare $MinimumEngineBuild")
    if int(stamp[1:]) < int(floor[1]):
        raise Refused(f"RayLink Engine {stamp} is below the minimum supported engine build b{floor[1]}")


def source_repository(root: pathlib.Path, source: str) -> tuple[pathlib.Path, str]:
    """(the repository that holds the project folder `source`, the folder's path in it): engine/... is the engine's."""
    return (root / "engine", source[len("engine/"):]) if source.startswith("engine/") else (root, source)


def head_blobs(run: Runner, root: pathlib.Path, source: str) -> dict[str, str]:
    """path under the project -> blob id at HEAD of the repository that holds source (engine/gamedata: the engine's)."""
    repo, inside = source_repository(root, source)
    prefix = "engine/" if source.startswith("engine/") else ""
    out: dict[str, str] = {}
    for item in must(run, ["git", "ls-tree", "-r", "-z", "HEAD", "--", inside], repo).split("\0"):
        meta, _, path = item.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            out[prefix + path] = parts[2]
    return out


def parts_text(folders: Iterable[str], root: pathlib.Path = ROOT) -> str:
    """The raylink_parts.txt of a package whose top-level folders are `folders`: one line per part folder (the installer
    is no part), sorted. The engine knows no mod (MOD-1) and goes into every build; another part goes where the set of
    tools/sets.txt that declares its project folder (PARTS) goes: a common or an anomaly set into every build ("*"), a
    build set into that build only. A declaration check_sets refuses and a part of no declared folder are refused, and
    so is a set that no part carries while its folder exists in the project `root`: a guessed line would hand one
    build's set to another build, or leave a build without its set. A set declared ahead of its folder is no error
    (tools/sets.txt) and has no part and no line yet."""
    try:
        sets = check_sets.parse_sets(SETS.read_text(encoding="utf-8-sig"))
    except (OSError, check_sets.SetsError) as e:
        raise Refused(f"tools/sets.txt: {e}")
    sources = {part.folder: part.source for part in PARTS}
    lines, carried = [PARTS_HEADER, "[parts]"], set()
    for part in sorted(set(folders) - {INSTALLER_DIR}):
        if part == ENGINE_PART:
            lines.append(f"{part} = *")
            continue
        source = sources.get(part)
        if source is None:
            raise Refused(f"part {part}: no row in PARTS of tools/release.py, so no set of tools/sets.txt can say "
                          "which builds it goes into")
        decl = next((s for s in sets if s.folder.casefold() == source.casefold()), None)
        if decl is None:
            raise Refused(f"part {part}: no set of tools/sets.txt declares the folder it comes from ({source}/)")
        carried.add(decl.name)
        lines.append(f"{part} = {decl.name if decl.kind == 'build' else '*'}")
    for decl in sets:
        if decl.name not in carried and (root / decl.folder).is_dir():
            raise Refused(f"set {decl.name} of tools/sets.txt ({decl.folder}/) is in no part of the package")
    return "\n".join(lines) + "\n"


def ships_game_file(relative: str) -> bool:
    path = pathlib.PurePosixPath(relative.casefold())
    return not (
        {"temp", "tmp", "__pycache__", ".git", ".vs"}.intersection(path.parts[:-1])
        or path.name in {"axr_options.ltx", "cache_dbg.ltx", "thumbs.db", "desktop.ini", ".ds_store"}
        or path.name.endswith((".bak", ".tmp", ".log", ".orig", ".back", ".swp", ".pyc", ".rej", ".old", "~"))
    )


def game_inventory(folder: pathlib.Path) -> dict[str, list[str]]:
    inventory: dict[str, list[str]] = {"included": [], "skipped": []}
    for path in folder.rglob("*"):
        if path.is_file():
            relative = path.relative_to(folder).as_posix()
            inventory["included" if ships_game_file(relative) else "skipped"].append(relative)
    return inventory


def require_inventory(expected: set[str], actual: set[str], origin: str) -> None:
    if expected != actual:
        raise Refused(f"{origin} inventory differs: missing {sorted(expected - actual)[:5]}, "
                      f"unexpected {sorted(actual - expected)[:5]}")


def check_inventory(root: pathlib.Path, package: zipfile.ZipFile, binaries: Iterable[str], nvidia: bool,
                    blobs: Optional[dict[str, dict[str, str]]] = None) -> None:
    expected = {"fomod/info.xml", "fomod/ModuleConfig.xml", PARTS_FILE, "anomaly-coop-release.txt"}
    expected.update(name for name in ("readme_eng.txt", "readme_rus.txt") if (root / "packaging" / name).is_file())
    expected.update(f"{ENGINE_PART}/bin/{name}" for name in binaries)
    if nvidia:
        expected.update(NV_TEXT)
    folders = set()
    for part in PARTS:
        prefix = f"{part.folder}/gamedata/"
        folders.add(prefix)
        if part.readme:
            expected.add(f"{part.folder}/{part.readme}")
        names = set(game_inventory(root / part.source)["included"])
        if blobs is not None:
            committed = {path[len(part.source) + 1:] for path in blobs[part.source]}
            require_inventory({path for path in committed if ships_game_file(path)}, names, part.source + " HEAD")
        expected.update(prefix + name for name in names)
    require_inventory(expected, {item.filename for item in package.infolist() if not item.is_dir()}, "package")
    folders.update(str(parent) + "/" for name in expected for parent in pathlib.PurePosixPath(name).parents
                   if parent != pathlib.PurePosixPath("."))
    for item in package.infolist():
        if item.is_dir() and (item.filename not in folders or item.file_size):
            raise Refused(f"unexpected directory in package inventory: {item.filename}")


def print_layout() -> int:
    """tools/package.ps1 runs this (python -I -B -c) for the parts it stages: one line of JSON with the engine part, the
    core part, PARTS_FILE and every row of PARTS in order. JSON escapes every letter outside ASCII, so a part's name
    reaches PowerShell whatever the console's code page."""
    print(json.dumps({"engine": ENGINE_PART, "core": CORE_PART, "parts_file": PARTS_FILE,
                      "dual_renderer_build": DUAL_RENDERER_BUILD,
                      "inventory": {part.folder: game_inventory(ROOT / part.source) for part in PARTS},
                      "parts": [part._asdict() for part in PARTS]}))
    return 0


def write_parts(stage: str) -> int:
    """tools/package.ps1 runs this on its stage (python -I -B -c) so that the package carries the text verify expects:
    writes PARTS_FILE for the stage's top-level folders, UTF-8 without BOM, LF, and prints its lines. A refusal is
    printed, nothing is written, and the exit code is 1."""
    root = pathlib.Path(stage)
    try:
        text = parts_text(path.name for path in root.iterdir() if path.is_dir())
    except Refused as e:
        print(e)
        return 1
    (root / PARTS_FILE).write_bytes(text.encode("utf-8"))
    print(f"{PARTS_FILE}: {'; '.join(text.splitlines()[2:])}")
    return 0


DUAL_RENDERER_BUILD = 75
# From this build the engine part carries rl-check.exe beside the game exes: the launcher's join check (engine/src/rl-check).
RL_CHECK_BUILD = 81
RL_CHECK_NAME = "rl-check.exe"
BUILD_ID_RX = re.compile(rb"<raylink-build-id>([ -;=?-~]{1,128})</raylink-build-id>")
SDK_MANIFEST = "engine/src/Layers/RayLinkFsr/sdk.json"
INTEL_MANIFEST = "engine/src/Layers/RayLinkFsr/intel-sdk.json"
NV_MANIFEST = "engine/src/Layers/RayLinkNv/sdk.json"
NV_TEXT_ROOT = "packaging/nvidia/gamedata"
NV_TEXT = {f"{CORE_PART}/gamedata/{rel}": f"{NV_TEXT_ROOT}/{rel}"
           for rel in ("configs/text/eng/st_coop_graphics_nv.xml", "configs/text/rus/st_coop_graphics_nv.xml")}
SDK_RUNTIME = {
    "amd_fidelityfx_dx12.dll": "PrebuiltSignedDLL/amd_fidelityfx_dx12.dll",
    "FidelityFX-AMD-LICENSE.txt": "LICENSE.txt",
    "FidelityFX-Microsoft-LICENSE.txt": "sdk/include/FidelityFX/host/backends/dx12/license.txt",
}
INTEL_RUNTIME = {
    "libxess.dll": "bin/libxess.dll",
    "libxess_fg.dll": "bin/libxess_fg.dll",
    "libxell.dll": "bin/libxell.dll",
    "XeSS-INTEL-LICENSE.txt": "LICENSE.txt",
}


def renderer_payload(root: pathlib.Path, build: int, engine_head: str = "", *,
                     nvidia: bool = False) -> dict[str, tuple[pathlib.Path, str]]:
    """Installed name -> (source, SHA-256). Packaging and release verification use the same CI outputs and SDK pins."""
    import check_gates

    ci = root / "engine-ci"
    outputs = {"DX11": check_gates.CI_EXE, "DX12": check_gates.CI_DX12_NV_EXE if nvidia else check_gates.CI_DX12_EXE}
    folder = ci.joinpath(*check_gates.CI_EXE).parent
    files = {}
    runtimes = {SDK_MANIFEST: SDK_RUNTIME}
    try:
        for api, output in outputs.items():
            path = ci.joinpath(*output)
            data = path.read_bytes()
            if not data.startswith(b"MZ") or b"-raylink_probe_dx12" not in data:
                raise Refused(f"{path.name}: expected a RayLink executable with the DX12 probe")
            markers = [key for key in outputs if f"RayLink renderer {key}".encode("ascii") in data]
            if markers != [api]:
                raise Refused(f"{path.name}: expected only the {api} renderer marker")
            if (b"RayLink NVIDIA Streamline" in data) != (api == "DX12" and nvidia):
                raise Refused(f"{path.name}: wrong NVIDIA build marker for the selected package")
            if check_gates.XESS_EXE_MARKER in data:
                if api != "DX12":
                    raise Refused(f"{path.name}: unexpected XeSS build marker")
                runtimes[INTEL_MANIFEST] = INTEL_RUNTIME
            check_exe_stamp(names_for("dev", str(build)), data)
            digest = sha256(data)
            if engine_head:
                source, why = check_gates.exe_source(root / "engine", path, ci, output)
                if source != engine_head or why:
                    raise Refused(f"{path.name} is not from engine HEAD {engine_head}: {'; '.join(why)}")
                if check_gates.sha256_of(path) != digest:
                    raise Refused(f"{path.name} changed during verification")
            files[EXE_NAME if api == "DX11" else DX12_NAME] = (path, digest)
        for manifest, entries in runtimes.items():
            pins = json.loads((root / manifest).read_text(encoding="utf-8-sig"))["files"]
            for name, key in entries.items():
                path = folder / name
                digest = sha256(path.read_bytes())
                if pins[key] != digest:
                    raise Refused(f"{name}: SHA-256 differs from {manifest}")
                files[name] = (path, digest)
        if nvidia:
            # Acquire.ps1 verifies NVIDIA's Authenticode signatures and pins these exact production
            # bytes. Keep the private directory intact, including every accompanying license.
            runtime = json.loads((root / NV_MANIFEST).read_text(encoding="utf-8-sig"))["runtime"]
            if not isinstance(runtime, dict) or not runtime:
                raise Refused(f"{NV_MANIFEST} has no NVIDIA runtime")
            for name, pin in runtime.items():
                if not re.fullmatch(r"[a-zA-Z0-9_.-]+\.(dll|txt|md)", name):
                    raise Refused(f"invalid NVIDIA runtime filename: {name}")
                path = folder / "RayLinkNv" / name
                digest = sha256(path.read_bytes())
                if pin != digest:
                    raise Refused(f"{name}: SHA-256 differs from {NV_MANIFEST}")
                files["RayLinkNv/" + name] = (path, digest)
        if build >= RL_CHECK_BUILD:
            path = folder / RL_CHECK_NAME
            data = path.read_bytes()
            if not data.startswith(b"MZ") or b"--json-version" not in data or b"--attempt-id" not in data:
                raise Refused(f"{RL_CHECK_NAME}: expected the join check of this engine")
            files[RL_CHECK_NAME] = (path, sha256(data))
        license_file = root / "engine/License.txt"
        files["X-Ray-LICENSE.txt"] = (license_file, sha256(license_file.read_bytes()))
    except (OSError, KeyError, ValueError, TypeError) as error:
        raise Refused(f"missing or invalid renderer package input: {error}") from error
    return files


def exe_build_id(data: bytes) -> str:
    """The build id a game exe says in a session (engine/src/xrCoop/coop_build_stamp.h); refused when there is not exactly one."""
    ids = set(BUILD_ID_RX.findall(data))
    if len(ids) != 1:
        raise Refused(f"expected one build id in the exe, found {len(ids)}")
    return next(iter(ids)).decode("ascii")


def engine_record(files: dict[str, tuple[pathlib.Path, str]], protocol: int) -> dict:
    """The `engine` block of a release for the launcher's join check, from renderer_payload's files: the build id of the default
    exe, the protocol and rl-check.exe by size and SHA-256. A DX12 exe of another build id is named, so nobody signs a
    release whose renderers cannot meet in one session unseen."""
    path, digest = files[RL_CHECK_NAME]
    ids = {name: exe_build_id(files[name][0].read_bytes()) for name in (EXE_NAME, DX12_NAME) if name in files}
    record = {"build_id": ids[EXE_NAME], "protocol": protocol,
              "check": {"file": RL_CHECK_NAME, "size": path.stat().st_size, "sha256": digest, "json_version": 1}}
    if ids.get(DX12_NAME, ids[EXE_NAME]) != ids[EXE_NAME]:
        record["dx12_build_id"] = ids[DX12_NAME]
    return record


def check_renderer_archive(root: pathlib.Path, package: zipfile.ZipFile,
                           files: dict[str, tuple[pathlib.Path, str]], nvidia: bool) -> None:
    prefix = f"{ENGINE_PART}/bin/"
    names = [item.filename for item in package.infolist() if not item.is_dir()]
    if len(names) != len({name.casefold() for name in names}):
        raise Refused("duplicate entries in the package")
    if {name for name in names if name.casefold().endswith("/st_coop_graphics_nv.xml")} != (set(NV_TEXT) if nvidia else set()):
        raise Refused("wrong graphics localization for the selected package")
    if nvidia:
        for name, source in NV_TEXT.items():
            if package.read(name) != (root / source).read_bytes():
                raise Refused(f"differs from the source: {name}")
    if not nvidia:
        for name in ("readme_eng.txt", "readme_rus.txt", "fomod/ModuleConfig.xml"):
            if name in names and re.search(rb"NVIDIA|DLSS|RayLinkNv", package.read(name), re.I):
                raise Refused(f"unexpected NVIDIA instructions in {name}")
    expected = {prefix + name for name in files}
    for name in names:
        if any(not part or part.endswith((" ", ".")) or ":" in part or "\\" in part for part in name.split("/")):
            raise Refused(f"ambiguous Windows package path: {name}")
        lower = name.casefold()
        if (lower.startswith(prefix.casefold()) or lower.endswith((".exe", ".dll"))) and name not in expected:
            raise Refused(f"unexpected engine file or binary: {name}")
    note = package.read("anomaly-coop-release.txt").decode("utf-8-sig")
    for name, (_, digest) in files.items():
        if prefix + name not in names or sha256(package.read(prefix + name)) != digest:
            raise Refused(f"missing or mismatched engine file: {name}")
        if not any(name in line and digest in line for line in note.splitlines()):
            raise Refused(f"anomaly-coop-release.txt lacks the hash of {name}")


def package_renderers(build: str, exe_hash: str, variant: str, archive: str = "") -> int:
    """PowerShell requests the staging list first, then checks the completed archive."""
    nvidia = variant == "nvidia"
    if variant not in ("standard", "nvidia") or (nvidia and int(build) < DUAL_RENDERER_BUILD):
        print("invalid renderer variant for this build")
        return 1
    if int(build) < DUAL_RENDERER_BUILD:
        if not archive:
            print("[]")
        return 0
    try:
        files = renderer_payload(ROOT, int(build), nvidia=nvidia)
        if files[EXE_NAME][1] != exe_hash:
            raise Refused("the selected DX11 exe differs from the CI build")
        if archive:
            with zipfile.ZipFile(archive) as package:
                check_renderer_archive(ROOT, package, files, nvidia)
                check_inventory(ROOT, package, files, nvidia)
        else:
            entries = [dict(destination=f"{ENGINE_PART}/bin/{name}", source=str(path), digest=digest)
                       for name, (path, digest) in files.items() if name != EXE_NAME]
            if nvidia:
                for name, source in NV_TEXT.items():
                    if not (ROOT / source).is_file():
                        raise Refused(f"missing graphics localization: {source}")
                    entries.append(dict(destination=name, source=str(ROOT / source), digest=""))
            print(json.dumps(entries))
    except (Refused, OSError, zipfile.BadZipFile) as error:
        print(error)
        return 1
    return 0


def check_metadata(root: pathlib.Path, package: zipfile.ZipFile, n: Names, project: str, engine: str,
                   files: dict[str, tuple[pathlib.Path, str]], run: Optional[Runner]) -> None:
    """Verify copied inputs before applying the same transformations as package.ps1."""
    def source(name: str) -> bytes:
        try:
            data = (root / name).read_bytes()
        except OSError as error:
            raise Refused(f"missing metadata source {name}") from error
        if run:
            blob = head_blobs(run, root, name).get(name)
            if blob not in (git_blob_id(data), git_blob_id(data.replace(b"\r\n", b"\n"))):
                raise Refused(f"metadata source differs from HEAD: {name}")
        return data

    copied = {"fomod/ModuleConfig.xml": "fomod/ModuleConfig.xml", "fomod/info.xml": "fomod/info.xml"}
    copied.update({f"{part.folder}/{part.readme}": "packaging/" + part.readme for part in PARTS if part.readme})
    for name in ("readme_eng.txt", "readme_rus.txt"):
        copied[name] = "packaging/" + name
    for name, path in copied.items():
        expected = source(path)
        if name == "fomod/info.xml":
            text = expected.decode("utf-8-sig")
            expected = re.sub(r"<Version>[^<]*</Version>", f"<Version>{n.version}</Version>", text).encode()
        if name not in package.namelist() or package.read(name) != expected:
            raise Refused(f"package metadata differs from source: {name}")

    source("tools/sets.txt")  # parts_text checks the generated launcher manifest.
    header = source("engine/src/xrCoop/coop_protocol.h")
    protocol = re.search(rb"kProtocolVersion\s*=\s*(\d+)", header)
    script = source("tools/package.ps1").decode("utf-8-sig").replace("\r\n", "\n")
    template = re.search(r'(?ms)^\$release = @"\n(.*?)\n"@$', script)
    if not protocol or not template:
        raise Refused("missing release metadata template or protocol")
    # Match the committed text literally. Only timestamps and the length of Git abbreviations vary.
    parts = ", ".join(p.folder + (f" ({p.note})" if p.note else "") for p in PARTS)
    counts = ", ".join(f"{p.folder}\\gamedata {len(game_inventory(root / p.source)['included'])}" for p in PARTS)
    runtime = "".join(f"runtime       {ENGINE_PART}/bin/{name}  sha256 {digest}\n"
                      for name, (_, digest) in files.items() if name != EXE_NAME)
    size = package.getinfo(f"{ENGINE_PART}/bin/{EXE_NAME}").file_size / (1024 * 1024)
    values = {"$Version": n.version, "$protocol": protocol[1].decode(), "$engineName": n.exe_labels[0],
              "$EngineMod": ENGINE_PART, "$ExeName": EXE_NAME, "$exeHash": files[EXE_NAME][1],
              "$([math]::Round($exe.Length / 1MB, 1))": f"{size:.1f}".removesuffix(".0"),
              "${extraNotes}": runtime, "$($Parts.Count)": str(len(PARTS)),
              "$partNames": parts, "$partFiles": counts}
    pattern = re.escape(template[1])
    for key, value in values.items():
        pattern = pattern.replace(re.escape(key), re.escape(value))
    for key, sha in (("$engineCommit", engine), ("$projectCommit", project)):
        pattern = pattern.replace(re.escape(key), "(?:" + "|".join(sha[:i] for i in range(7, len(sha) + 1)) + ")")
    for key in ("$built", "$((Get-Date).ToString('yyyy-MM-dd HH:mm'))"):
        pattern = pattern.replace(re.escape(key), r"\d{4}-\d\d-\d\d \d\d:\d\d")
    note = package.read("anomaly-coop-release.txt").decode("utf-8")
    if not re.fullmatch(pattern.replace("\n", "\r\n"), note):
        raise Refused("generated release metadata differs from the package template")


def check_package(root: pathlib.Path, n: Names, archive: pathlib.Path, exe_hash: str, project: str, engine: str,
                  protocol: Optional[int], run: Optional[Runner] = None, *, nvidia: bool = False) -> dict:
    """The package against the sources (from audit_package.py and the verify of b56 / dev-42.1). With a runner, every
    layer entry must also be HEAD's blob of that file: only committed (and so gated) files ship."""
    compared = 0
    # (prefix in the package, folder in the project) of every part's gamedata/
    layers = [(f"{part.folder}/gamedata/", part.source) for part in PARTS]
    sources = [source for _, source in layers] + ([NV_TEXT_ROOT] if nvidia else [])
    blobs = {source: head_blobs(run, root, source) for source in sources} if run else {}
    with zipfile.ZipFile(archive) as package:
        if package.testzip() is not None:
            raise Refused("the package has a broken entry")
        names = package.namelist()
        if len(names) != len(set(names)):
            raise Refused("duplicate entries in the package")
        if any("\\" in x or x.startswith("/") or ".." in x.split("/") for x in names):
            raise Refused("an entry path is not relative")
        build = int(n.build.split(".")[0])
        if nvidia and build < DUAL_RENDERER_BUILD:
            raise Refused("--nvidia requires a dual-renderer build")
        renderer_hashes = {}
        if build >= DUAL_RENDERER_BUILD:
            if not engine:
                raise Refused("missing engine HEAD for renderer verification")
            if run:
                for source in [SDK_MANIFEST, "engine/License.txt"] + ([NV_MANIFEST] if nvidia else []):
                    blob = head_blobs(run, root, source).get(source)
                    data = (root / source).read_bytes()
                    if blob not in (git_blob_id(data), git_blob_id(data.replace(b"\r\n", b"\n"))):
                        raise Refused(f"{source} differs from engine HEAD")
            files = renderer_payload(root, build, engine, nvidia=nvidia)
            check_renderer_archive(root, package, files, nvidia)
            check_inventory(root, package, files, nvidia, blobs if run else None)
            check_metadata(root, package, n, project, engine, files, run)
            renderer_hashes = {name: digest for name, (_, digest) in files.items()}
        if sha256(package.read(f"{ENGINE_PART}/bin/{EXE_NAME}")) != exe_hash:
            raise Refused("the package's exe is not the exe being released")
        text = package.read("anomaly-coop-release.txt").decode("utf-8-sig")
        wanted = [f"Anomaly Coop {n.version}", project[:7], engine[:7], exe_hash]
        if protocol is not None:
            wanted.append(f"protocol      {protocol}")
        for value in wanted:
            if value not in text:
                raise Refused(f"anomaly-coop-release.txt lacks {scrub(value)!r}")
        if not any(re.search(rf"^engine +{re.escape(label)}, commit ", text, re.M) for label in n.exe_labels):
            raise Refused("anomaly-coop-release.txt names no engine label of this build")
        version = ET.fromstring(package.read("fomod/info.xml")).find("Version")
        if version is None or version.text != n.version:
            raise Refused(f"fomod/info.xml version is not {n.version}")
        ET.fromstring(package.read("fomod/ModuleConfig.xml"))
        if PARTS_FILE not in names:
            raise Refused(f"the package has no {PARTS_FILE} (tools/package.ps1 writes it): the launcher could not tell "
                          "which part goes into which build")
        parts = parts_text((name.split("/", 1)[0] for name in names if "/" in name), root)
        if package.read(PARTS_FILE) != parts.encode("utf-8"):
            raise Refused(f"{PARTS_FILE} is not what tools/sets.txt yields for this package: package it again")
        for name in names:
            if name.endswith("/"):
                continue
            if any(part in name for part in ("/temp/", "__pycache__")) or name.endswith((".pdb", ".log", ".pyc", ".env")):
                raise Refused(f"a file that must not ship: {name}")
            for prefix, source in layers:
                if name.startswith(prefix):
                    data = package.read(name)
                    folder, rel = source, source + "/" + name[len(prefix):]
                    if nvidia and name in NV_TEXT:
                        folder, rel = NV_TEXT_ROOT, NV_TEXT[name]
                    if data != (root / rel).read_bytes():
                        raise Refused(f"differs from the source: {name}")
                    if run:
                        blob = blobs[folder].get(rel)
                        if blob is None:
                            raise Refused(f"not committed (no blob at HEAD): {name}")
                        if blob not in (git_blob_id(data), git_blob_id(data.replace(b"\r\n", b"\n"))):
                            raise Refused(f"differs from HEAD's blob (an uncommitted change): {name}")
                    compared += 1
    result: dict = {"entries": len(names), "compared": compared}
    if renderer_hashes:
        result["engine_files_sha256"] = renderer_hashes
        result["nvidia"] = nvidia
    return result


def is_ancestor(run: Runner, root: pathlib.Path, older: str, newer: str) -> bool:
    """git merge-base --is-ancestor: older is newer or one of its ancestors (exit 0); 1: it is not; else refused."""
    done = run(["git", "merge-base", "--is-ancestor", older, newer], root)
    if done.returncode not in (0, 1):
        raise Refused(f"git merge-base --is-ancestor {older} {newer} failed ({done.returncode}): "
                      f"{scrub((done.stderr or '')[-300:])}")
    return done.returncode == 0


def choose_since(n: Names, run: Runner, root: pathlib.Path, since: Optional[str], override: bool) -> tuple[str, str]:
    """(the tag verify gates from, the last release tag of the channel). Another --since only widens the gated range
    (review 2, B14): with --since-override, and only an ancestor of the last release."""
    tags = must(run, ["git", "tag", "--list"], root).split()
    last = last_release_tag(tags, n.channel, n.tag)
    if since is None:
        if last is None:
            raise Refused(f"no earlier {n.channel} release tag here: fetch the tags (git fetch --tags) and run verify "
                          "again")
        return last, last
    if since != last:
        if not override:
            raise Refused(f"--since {since} is not the last {n.channel} release {last or '(none here)'}: verify gates "
                          "from the last release of the channel (a later start would leave commits ungated)")
        if last is not None and not is_ancestor(run, root, since, last):
            raise Refused(f"--since {since} is not an ancestor of the last {n.channel} release {last}: an override may "
                          "only widen the gated range, never narrow it")
        print(f"verify: --since-override: gating from {since}, not from the last {n.channel} release "
              f"{last or '(none here)'}")
    return since, last or ""


def check_stand_renderers(stand: pathlib.Path, hashes: dict[str, str]) -> None:
    import check_gates

    expected = {name for name in hashes if name.lower().endswith((".exe", ".dll"))}
    try:
        files = check_gates.stand_renderer_files(stand)
        require_inventory(expected, set(files), "stand renderer")
        for name, path in files.items():
            if sha256(path.read_bytes()) != hashes[name]:
                raise Refused(f"stand binary differs from verified package: {path}")
    except (OSError, ValueError) as error:
        raise Refused(f"cannot verify stand renderer files: {error}") from error


def verify(n: Names, root: pathlib.Path, since: Optional[str], exe: pathlib.Path, run: Runner = default_runner,
           archive: Optional[pathlib.Path] = None, since_override: bool = False, waiver: Optional[str] = None,
           *, stand: Optional[pathlib.Path] = None, nvidia: bool = False, engine_source: Optional[str] = None) -> dict:
    work = root / n.work
    check_engine_source(n, engine_source)
    if waiver:
        check_waiver(root, waiver)
    since, last = choose_since(n, run, root, since, since_override)
    # review 6, residual (a): one copy of the exe in temp/<tag>/ is what the gate judges, what the label, the hash and
    # the package are checked against, and what draft uploads; it may not change while verify runs
    asset = work / EXE_NAME  # the engine release's one asset, under the name players install
    judged = exe
    if exe.is_file():
        work.mkdir(parents=True, exist_ok=True)
        if asset.resolve() != exe.resolve():
            shutil.copy2(exe, asset)
        judged = asset
    before = sha256(judged.read_bytes()) if judged.is_file() else None
    shown, waived = gate_checks(run, root, since, judged, waiver, stand=stand)
    for line in shown:
        print("verify:", line)
    engine = root / "engine"
    for repo in (root, engine):
        if must(run, ["git", "status", "--porcelain", "--untracked-files=no"], repo):
            raise Refused(f"uncommitted changes in {repo.name}")
    # an untracked product file is in no HEAD and in no mark (the engine's: the exe may hold it; review 3, C12): the
    # project folder of every part, and the engine's source
    product: dict[pathlib.Path, list[str]] = {root: [], engine: ["src"]}
    for part in PARTS:
        repo, inside = source_repository(root, part.source)
        product[repo].append(inside)
    if nvidia:
        product[root].append(NV_TEXT_ROOT)
    for repo, paths in product.items():
        untracked = must(run, ["git", "status", "--porcelain", "--untracked-files=all", "--", *paths], repo)
        if untracked:
            raise Refused(f"untracked product files in {repo.name}: "
                          + "; ".join(l.strip() for l in untracked.splitlines()[:5]) + ": commit or remove them")
    project = must(run, ["git", "rev-parse", "HEAD"], root)
    engine_sha = must(run, ["git", "rev-parse", "HEAD"], engine)
    if n.channel == "stable":
        tags = must(run, ["git", "tag", "--list", "--points-at", project], root).split()
        if not dev_tags_of(n, tags):
            raise Refused(f"Stable {n.tag} ships only what went out to Dev first: no dev-{n.build} tag on {project[:8]}")
    if not judged.is_file():
        raise Refused(f"no exe {exe}")
    data = judged.read_bytes()
    exe_hash = sha256(data)
    if exe_hash != before:
        raise Refused(f"the exe {judged} changed while verify ran (the gate judged other bytes): run verify again")
    check_exe_stamp(n, data)
    archive = archive or root / "releases" / n.asset
    if not archive.is_file():
        raise Refused(f"no package {archive} (tools/package.ps1 makes it)")
    zip_hash = sha256(archive.read_bytes())
    package = check_package(root, n, archive, exe_hash, project, engine_sha, protocol_version(root), run, nvidia=nvidia)
    if int(n.build.split(".")[0]) >= DUAL_RENDERER_BUILD:
        import check_gates
        check_stand_renderers(stand or check_gates.DEFAULT_STAND, package["engine_files_sha256"])
    for repo in (root, engine):
        diff = run(["git", "diff", since, "HEAD", "--"], repo)
        if diff.returncode != 0:
            raise Refused(f"git diff {since}..HEAD failed in {repo.name}")
        if any(re.search(p, (diff.stdout or "").encode("utf-8", "replace")) for p in SECRET_PATTERNS):
            raise Refused(f"secret-like content in the public diff of {repo.name}")
    for notes in NOTES:
        path = work / notes
        problems = notes_problems(path.read_text(encoding="utf-8")) if path.is_file() else [f"{notes} missing"]
        if problems:
            raise Refused(f"{n.work}/{notes}: " + "; ".join(problems))
    work.mkdir(parents=True, exist_ok=True)
    if sha256(asset.read_bytes()) != exe_hash:
        raise Refused(f"the exe {asset} changed while verify ran: run verify again")
    if sha256(archive.read_bytes()) != zip_hash:
        raise Refused(f"the archive {archive} changed while verify ran: run verify again")
    result = dict(asdict(n), project=project, engine=engine_sha, archive=str(archive.resolve()), zip_sha256=zip_hash,
                  exe=str(asset), exe_source=str(exe), exe_built_from=engine_sha, exe_sha256=exe_hash, since=since,
                  since_override=since != last, owner_waiver=waiver or None, waived=waived,
                  last_release=last, notes_sha256=notes_digests(work), engine_source=engine_source, **package)
    (work / "verified.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verify: OK, {package['entries']} entries, {package['compared']} compared, exe {exe_hash[:8]}")
    return result


# ---- draft and publish (GitHub) ----------------------------------------------------------------------------------------

@dataclass
class Step:
    args: list[str]
    cwd: str
    network: bool  # talks to GitHub
    repo: str

    def text(self) -> str:
        return scrub(" ".join(self.args))


def check_engine_source(n: Names, engine_source: Optional[str]) -> None:
    """--engine-source keep: Dev ships the exe and the Coop package, the public Engine source stays as it is."""
    if engine_source is None:
        return
    if engine_source != "keep" or n.channel != "dev":
        raise Refused("--engine-source keep exists only for --channel dev")
    if int(n.build.split(".")[0]) < DUAL_RENDERER_BUILD:
        raise Refused(f"--engine-source keep needs a build of {DUAL_RENDERER_BUILD} or later")


def draft_plan(n: Names, verified: dict, snapshot: str, root: pathlib.Path) -> list[Step]:
    """Preflight both repositories before either atomic branch and tag push."""
    work = root / n.work
    engine = root / "engine"
    steps: list[Step] = []
    targets = [(ENGINE_REPO, engine, snapshot, work / EXE_NAME, work / "notes-engine.md", n.engine_title),
               (COOP_REPO, root, verified["project"], pathlib.Path(verified["archive"]), work / "notes-coop.md", n.coop_title)]
    modern = int(n.build.split(".")[0]) >= DUAL_RENDERER_BUILD
    for dry in (True, False):
        for repo, cwd, sha, *_ in targets:
            url = f"https://github.com/{ORG}/{repo}.git"
            refs = [f"{sha}:refs/tags/{n.tag}"]
            if (modern or n.moves_main) and not (repo == ENGINE_REPO and verified.get("engine_source") == "keep"):
                refs.append(f"{sha}:refs/heads/{release_branch(n)}")
            options = (["--dry-run"] if dry else []) + ["--atomic", "--no-follow-tags"]
            steps.append(Step(["git", "push", *options, url, *refs], str(cwd), True, repo))
    for repo, cwd, sha, asset, notes, title in targets:
        create = ["gh", "release", "create", n.tag, str(asset), "--repo", f"{ORG}/{repo}", "--verify-tag", "--draft",
                  "--latest=false", "--title", title, "--notes-file", str(notes)]
        if n.prerelease:
            create.insert(create.index("--draft") + 1, "--prerelease")
        steps.append(Step(create, str(root), True, repo))
    return steps


def publish_plan(n: Names, root: pathlib.Path) -> list[Step]:
    steps = []
    for repo in (ENGINE_REPO, COOP_REPO):
        edit = ["gh", "release", "edit", n.tag, "--repo", f"{ORG}/{repo}", "--draft=false"]
        edit += ["--prerelease", "--latest=false"] if n.prerelease else ["--prerelease=false", "--latest=true"]
        steps.append(Step(edit, str(root), True, repo))
    return steps


def gh_json(run: Runner, root: pathlib.Path, path: str) -> dict:
    return json.loads(must(run, ["gh", "api", path], root))


def load_verified(n: Names, root: pathlib.Path, run: Runner, engine_source: Optional[str] = None) -> dict:
    """verified.json of this tag and channel, both HEADs as verified, the notes as verified."""
    work = root / n.work
    path = work / "verified.json"
    if not path.is_file():
        raise Refused(f"no {n.work}/verified.json: run verify first")
    verified = json.loads(path.read_text(encoding="utf-8"))
    if verified.get("tag") != n.tag or verified.get("channel") != n.channel:
        raise Refused(f"verified.json is of {verified.get('tag')} / {verified.get('channel')}, not {n.tag} / {n.channel}")
    check_engine_source(n, engine_source)
    if verified.get("engine_source") != engine_source:
        raise Refused(f"--engine-source {engine_source or 'unset'} differs from verified.json "
                      f"({verified.get('engine_source') or 'unset'}): run verify again")
    for local, key in ((root, "project"), (root / "engine", "engine")):
        if must(run, ["git", "rev-parse", "HEAD"], local) != verified.get(key):
            raise Refused(f"{local.name} HEAD moved since verify (verified {str(verified.get(key))[:8]}): run verify again")
    check_notes(n, work, verified)
    if int(n.build.split(".")[0]) >= DUAL_RENDERER_BUILD:
        # Draft and publish use the exact variant verified earlier. Fail before any network
        # operation if a second packaging run replaced either local asset at the same path.
        files = verified.get("engine_files_sha256", {})
        includes_nv = any(name.startswith("RayLinkNv/") for name in files)
        if DX12_NAME not in files or verified.get("nvidia") is not includes_nv:
            raise Refused("verified.json has a missing or inconsistent renderer variant: run verify again")
        for path, key in ((work / EXE_NAME, "exe_sha256"), (pathlib.Path(verified["archive"]), "zip_sha256")):
            if not path.is_file() or sha256(path.read_bytes()) != verified.get(key):
                raise Refused(f"{path} changed since verify: run verify again")
    return verified


def published_asset(run: Runner, root: pathlib.Path, repo: str, tag: str, name: str) -> str:
    release = gh_json(run, root, f"repos/{ORG}/{repo}/releases/tags/{tag}")
    assets = release.get("assets", [])
    if (release.get("tag_name") != tag or release.get("draft") is not False or not release.get("prerelease")
            or len(assets) != 1 or assets[0].get("name") != name):
        raise Refused(f"{repo}: expected a published Dev release with {name}")
    return assets[0].get("digest", "")


def installed_hashes(path: pathlib.Path) -> dict[str, str]:
    # Stable changes the version and release note. Every installed file must survive promotion unchanged.
    with zipfile.ZipFile(path) as archive:
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        if len(names) != len({name.casefold() for name in names}):
            raise Refused(f"duplicate files in {path.name}")
        return {name: sha256(archive.read(name)) for name in names
                if name not in ("anomaly-coop-release.txt", "fomod/info.xml")}


def check_dev_payload(n: Names, verified: dict, tags: Sequence[str], run: Runner, root: pathlib.Path) -> str:
    expected = installed_hashes(pathlib.Path(verified["archive"]))
    prefix = ENGINE_PART + "/bin/"
    binaries = {name[len(prefix):]: value for name, value in expected.items() if name.startswith(prefix)}
    if (binaries != verified["engine_files_sha256"] or binaries.get(EXE_NAME) != verified["exe_sha256"]
            or any(name.startswith("RayLinkNv/") for name in binaries) != verified["nvidia"]):
        raise Refused("Stable renderer payload differs from verification")
    # Engine releases point to public snapshots with their own commit IDs. Compare the actual source trees.
    tree = must(run, ["git", "rev-parse", verified["engine"] + "^{tree}"], root / "engine")
    engine_tags = remote_tags(run, root, ENGINE_REPO)
    errors = []
    for tag in tags:
        try:
            if tag not in engine_tags:
                raise Refused("missing engine tag")
            commit = gh_json(run, root, f"repos/{ORG}/{ENGINE_REPO}/git/commits/{engine_tags[tag]}")
            if commit.get("tree", {}).get("sha") != tree:
                raise Refused("engine source differs")
            if published_asset(run, root, ENGINE_REPO, tag, EXE_NAME) != "sha256:" + verified["exe_sha256"]:
                raise Refused("published engine executable differs")
            name = names_for("dev", tag[len("dev-"):]).asset
            digest = published_asset(run, root, COOP_REPO, tag, name)
            with tempfile.TemporaryDirectory(dir=root / n.work) as directory:
                must(run, ["gh", "release", "download", tag, "--repo", f"{ORG}/{COOP_REPO}",
                           "--pattern", name, "--dir", directory], root)
                archive = pathlib.Path(directory) / name
                if "sha256:" + sha256(archive.read_bytes()) != digest:
                    raise Refused("download differs from published digest")
                actual = installed_hashes(archive)
                require_inventory(set(expected), set(actual), "published Dev")
                for path, value in expected.items():
                    if actual[path] != value:
                        raise Refused(f"published file differs: {path}")
            print(f"draft: Stable matches published {tag} sources and installed files")
            return engine_tags[tag]
        except (Refused, OSError, zipfile.BadZipFile) as error:
            errors.append(f"{tag}: {error}")
    raise Refused("no matching published Dev payload: " + "; ".join(errors))


def check_published_since(n: Names, verified: dict, run: Runner, root: pathlib.Path) -> Optional[str]:
    """The gated range starts at the last published release of the channel; Stable went out as dev-<N> first."""
    published = remote_tags(run, root, COOP_REPO)
    last = last_release_tag(list(published), n.channel, n.tag)
    since = verified.get("since")
    if since != last:
        if not verified.get("since_override"):
            raise Refused(f"verify gated from {since}, but the last published {n.channel} release is {last}: "
                          f"fetch the tags (git fetch --tags) and run verify again")
        if last is not None and not is_ancestor(run, root, str(since), published[last]):
            raise Refused(f"verify gated from {since}, which is not an ancestor of the last published {n.channel} "
                          f"release {last}: an override may only widen the gated range, never narrow it")
        print(f"draft: --since-override: gated from {since}; the last published {n.channel} release is {last}")
    if n.channel == "stable":
        dev = [t for t in dev_tags_of(n, list(published)) if published[t] == verified["project"]]
        if not dev:
            raise Refused(f"Stable {n.tag}: no published dev-{n.build} tag on the project commit "
                          f"{verified['project'][:8]}: a build goes to Dev first")
        if int(n.build) >= DUAL_RENDERER_BUILD:
            return check_dev_payload(n, verified, dev, run, root)
    return None


def release_of_tag(run: Runner, root: pathlib.Path, repo: str, tag: str, *, missing_ok: bool = False) -> dict:
    """The release of `tag` in `repo`, a draft included. GitHub serves releases/tags/<tag> for published releases only:
    a draft is 404 there (Dev 57, 2026-11-21: the draft step made both drafts, then its own check refused). The list
    holds drafts for a writer of the repository."""
    items = json.loads(must(run, ["gh", "api", f"repos/{ORG}/{repo}/releases?per_page=100"], root))
    found = [r for r in items if isinstance(r, dict) and r.get("tag_name") == tag] if isinstance(items, list) else []
    if not found and missing_ok:
        return {}
    if len(found) != 1:
        raise Refused(f"{repo}: {len(found)} release(s) of the tag {tag}")
    return found[0]


def check_drafts(n: Names, verified: dict, run: Runner, root: pathlib.Path) -> None:
    for repo, key in ((ENGINE_REPO, "exe_sha256"), (COOP_REPO, "zip_sha256")):
        data = release_of_tag(run, root, repo, n.tag)
        assets = data.get("assets", [])
        if not data.get("draft") or bool(data.get("prerelease")) != n.prerelease or len(assets) != 1:
            raise Refused(f"{repo}: the draft is not as made (draft {data.get('draft')}, prerelease "
                          f"{data.get('prerelease')}, {len(assets)} asset(s))")
        if assets[0].get("digest") != "sha256:" + verified[key]:
            raise Refused(f"{repo}: the uploaded asset's digest differs from verified.json")


def public_engine_main(run: Runner, root: pathlib.Path, stable: bool) -> str:
    url = f"https://github.com/{ORG}/{ENGINE_REPO}.git"
    refs = must(run, ["git", "ls-remote", url, "refs/heads/main"], root).split()
    if not refs:
        raise Refused(f"{ENGINE_REPO} has no public main to base the engine snapshot on")
    main = refs[0]
    if stable:
        engine = root / "engine"
        must(run, ["git", "fetch", "--no-tags", "-q", url, "main"], engine)
        branch = run(["git", "rev-parse", "--verify", "--quiet", "refs/heads/publish"], engine)
        if branch.returncode == 0 and (branch.stdout or "").strip() == main:
            return main
        if must(run, ["git", "tag", "--list", "--points-at", main], engine) or is_ancestor(run, engine, main, "HEAD"):
            return main
        raise Refused(f"{ENGINE_REPO} main ({main[:12]}) has commits made outside this checkout's releases: "
                      "bring them into the engine's coop branch before publishing")
    return main


def private_coop_path(path: str) -> bool:
    allowed = {"docs/COOP_API.md", "docs/debug.md", "docs/debug.ru.md",
               "docs/game-settings.md", "docs/game-settings.ru.md"}
    first = path.split("/", 1)[0].lower()
    return (first in {".claude", ".codex", ".opencode", ".agents"}
            or path.lower().startswith("tests/tools/fixtures/schedule/build-57/")
            or (first == "docs" and path not in allowed)
            or ("/" not in path and pathlib.PurePosixPath(path).suffix.lower()
                in {".md", ".rst", ".adoc", ".pdf", ".doc", ".docx", ".odt"}
                and path not in {"README.md", "README.ru.md"}))


def check_public_sources(root: pathlib.Path, verified: dict, run: Runner) -> None:
    history = must(run, ["git", "-c", "core.quotePath=false", "log", "--full-history", "--diff-merges=separate",
                         "--root", "--no-renames",
                         "--format=", "--name-only", "-z", verified["project"]], root)
    for path in history.split("\0"):
        path = path.lstrip("\n")
        if private_coop_path(path):
            raise Refused(f"internal path in Coop history: {path}")
    if verified.get("engine_source") == "keep":
        return  # the Engine tree is not published
    tree = must(run, ["git", "-c", "core.quotePath=false", "ls-tree", "-rz", "--name-only",
                      verified["engine"]], root / "engine")
    for path in tree.split("\0"):
        lower = path.lower()
        if lower in {"headless_audit.md", "src/xrgame/coop/readme.md", "agents.md", "claude.md", "tz.md", "spec.md",
                     "design.md", "modlog.md", "docs/code_rules.md", "docs/testers.md"} or lower.startswith(
                         ("docs/plans/", "docs/reviews/", "logic-md/", "temp/")):
            raise Refused(f"internal path in Engine tree: {path}")


def release_branch(n: Names) -> str:
    return "main" if n.moves_main else "dev"


def branch_refs(n: Names, repo: str, local: pathlib.Path, run: Runner) -> tuple[str, str, str]:
    url = f"https://github.com/{ORG}/{repo}.git"
    main, dev, tag = "refs/heads/main", "refs/heads/dev", f"refs/tags/{n.tag}"
    lines = must(run, ["git", "ls-remote", url, main, dev, tag], local).splitlines()
    refs = {ref: sha for sha, ref in (line.split() for line in lines)}
    if not refs.get(main) or not refs.get(dev):
        raise Refused(f"{repo}: both main and dev must exist")
    must(run, ["git", "fetch", "--no-tags", "--no-write-fetch-head", url, main, dev], local)
    if not is_ancestor(run, local, refs[main], refs[dev]):
        raise Refused(f"{repo}: main and dev have diverged")
    return refs[main], refs[dev], refs.get(tag, "")


def new_dev_snapshot(n: Names, root: pathlib.Path, run: Runner, parent: str, source: str) -> str:
    # A fast-forward alone cannot protect edits made directly in the public snapshot:
    # replacing its entire tree would silently undo them. Prove the parent is in the source lineage.
    engine = root / "engine"
    message = must(run, ["git", "show", "-s", "--format=%B", parent], engine)
    previous = re.findall(r"^Source tree: ([0-9a-f]{40})$", message, re.M)
    if len(previous) != 1 or not is_ancestor(run, engine, previous[0], source):
        raise Refused("public Engine dev has no unique source ancestor of the verified engine")
    if must(run, ["git", "rev-parse", previous[0] + "^{tree}"], engine) != must(
            run, ["git", "rev-parse", parent + "^{tree}"], engine):
        raise Refused("public Engine dev differs from its recorded source tree")
    tree = must(run, ["git", "rev-parse", source + "^{tree}"], engine)
    return must(run, ["git", "commit-tree", tree, "-p", parent, "-m", n.engine_title, "-m", f"Source tree: {source}"], engine)


def save_once(path: pathlib.Path, data: dict) -> None:
    if path.is_file():
        if json.loads(path.read_text(encoding="utf-8")) != data:
            raise Refused(f"{path.name} belongs to a different release attempt")
        return
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2)


def branch_targets(n: Names, root: pathlib.Path, verified: dict, run: Runner, promoting: Optional[str],
                   publishing: bool) -> tuple[dict, set[str]]:
    """Check both repositories before changing either. Only resume a tag created for these exact inputs."""
    work = root / n.work
    receipt = work / "source-targets.json"
    saved = json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}
    locals_by_repo = {COOP_REPO: root, ENGINE_REPO: root / "engine"}
    keep = verified.get("engine_source") == "keep"
    refs = {repo: branch_refs(n, repo, local, run) for repo, local in locals_by_repo.items()}
    if n.moves_main:
        if not promoting:
            raise Refused("no published Dev engine snapshot to promote")
        snapshot = promoting
    elif keep and saved:
        snapshot = saved.get(ENGINE_REPO, "")
        if snapshot != refs[ENGINE_REPO][1]:
            raise Refused("public Engine dev moved since the saved attempt")
    elif saved:
        snapshot = saved.get(ENGINE_REPO, "")
        # A saved but unpushed object must still have exactly the public parent.
        _, dev, tag = refs[ENGINE_REPO]
        if not tag and not publishing:
            parents = must(run, ["git", "rev-list", "--parents", "-n", "1", snapshot], root / "engine")
            if parents.split() != [snapshot, dev]:
                raise Refused("saved snapshot no longer extends public Engine dev")
    elif publishing or any(tag for _, _, tag in refs.values()):
        raise Refused("missing release targets for an existing tag or publish attempt")
    elif keep:
        snapshot = refs[ENGINE_REPO][1]  # the tag goes on the public dev head; no source is pushed
    else:
        snapshot = new_dev_snapshot(n, root, run, refs[ENGINE_REPO][1], verified["engine"])
    targets = {ENGINE_REPO: snapshot, COOP_REPO: verified["project"], "tag": n.tag,
               **{key: verified.get(key) for key in ("engine", "zip_sha256", "exe_sha256", "notes_sha256")}}
    if keep:
        targets["engine_source"] = "keep"
    if saved != targets and (saved or publishing or any(tag for _, _, tag in refs.values())):
        raise Refused("release targets differ from the saved attempt")
    engine = root / "engine"
    if not keep and must(run, ["git", "rev-parse", snapshot + "^{tree}"], engine) != must(
            run, ["git", "rev-parse", verified["engine"] + "^{tree}"], engine):
        raise Refused("public Engine snapshot differs from the verified tree")
    pushed = set()
    for repo, local in locals_by_repo.items():
        main, dev, tag = refs[repo]
        old = main if n.moves_main else dev
        target = targets[repo]
        if tag or publishing:
            if tag != target or old != target:
                raise Refused(f"{repo}: release tag or {release_branch(n)} differs from the saved target")
            pushed.add(repo)
        elif not is_ancestor(run, local, old, target):
            raise Refused(f"{repo}: {release_branch(n)} cannot fast-forward to this release")
        if n.moves_main and not is_ancestor(run, local, target, dev):
            raise Refused(f"{repo}: Stable target is outside dev")
        if must(run, ["git", "tag", "--list", n.tag], local):
            if must(run, ["git", "rev-parse", f"refs/tags/{n.tag}^{{commit}}"], local) != target:
                raise Refused(f"{repo}: conflicting local tag {n.tag}")
    return targets, pushed


def release_progress(n: Names, root: pathlib.Path, verified: dict, run: Runner, pushed: set[str], *,
                     started: bool, allow_missing: bool) -> tuple[set[str], set[str]]:
    """Distinguish our drafts, completed edits and unrelated releases before deciding what remains."""
    existing, public = set(), set()
    for repo, key in ((ENGINE_REPO, "exe_sha256"), (COOP_REPO, "zip_sha256")):
        data = release_of_tag(run, root, repo, n.tag, missing_ok=allow_missing)
        if data:
            assets = data.get("assets", [])
            name = EXE_NAME if repo == ENGINE_REPO else n.asset
            if (repo not in pushed or data.get("prerelease") != n.prerelease or len(assets) != 1
                    or assets[0].get("name") != name or assets[0].get("digest") != "sha256:" + verified[key]):
                raise Refused(f"{repo}: existing release differs from verified draft")
            existing.add(repo)
            if data.get("draft") is not True:
                if not started or data.get("draft") is not False:
                    raise Refused(f"{repo}: already published outside this attempt")
                public.add(repo)
        latest = gh_json(run, root, f"repos/{ORG}/{repo}/releases/latest")
        before = root / n.work / f"{repo}-stable-before.json"
        if not before.is_file():
            if pushed or not allow_missing:
                raise Refused(f"{repo}: missing saved Stable release")
            save_once(before, latest)
        if n.moves_main and repo in public:
            if latest.get("tag_name") != n.tag:
                raise Refused(f"{repo}: published Stable is not latest")
        elif not latest.get("id") or latest["id"] != json.loads(before.read_text(encoding="utf-8")).get("id"):
            raise Refused(f"{repo}: Stable latest changed during release")
    return existing, public


def branch_release(n: Names, root: pathlib.Path, verified: dict, run: Runner, publishing: bool) -> list[Step]:
    """Each remote push is atomic. Re-read both remotes on retry, including after a partial GitHub edit."""
    work = root / n.work
    check_public_sources(root, verified, run)
    promoting = check_published_since(n, verified, run, root)
    targets, pushed = branch_targets(n, root, verified, run, promoting, publishing)
    intent = work / "publishing.json"
    resuming = intent.is_file()
    if resuming:
        save_once(intent, targets)
    existing, public = release_progress(n, root, verified, run, pushed, started=resuming,
                                        allow_missing=not publishing and not resuming)
    save_once(work / "source-targets.json", targets)
    if publishing:
        # Save only after both drafts passed. A retry may then find one or both already published.
        save_once(intent, targets)
        steps = [step for step in publish_plan(n, root) if step.repo not in public]
    else:
        steps = [step for step in draft_plan(n, verified, targets[ENGINE_REPO], root)
                 if step.repo not in (pushed if step.args[0] == "git" else existing)]
    for step in steps:
        print("run: " + step.text())
        must(run, step.args, pathlib.Path(step.cwd))
    _, pushed = branch_targets(n, root, verified, run, promoting, publishing=True)
    _, public = release_progress(n, root, verified, run, pushed, started=publishing or resuming, allow_missing=False)
    if publishing:
        if public != pushed:
            raise Refused("both releases must be public before recording local tags")
        for repo, local in ((ENGINE_REPO, root / "engine"), (COOP_REPO, root)):
            if not must(run, ["git", "tag", "--list", n.tag], local):
                must(run, ["git", "tag", n.tag, targets[repo]], local)
    print("publish: verified both releases" if publishing else "draft: verified release targets")
    return steps


def draft(n: Names, root: pathlib.Path, run: Runner, dry_run: bool, engine_source: Optional[str] = None) -> list[Step]:
    work = root / n.work
    verified = load_verified(n, root, run, engine_source)
    engine = root / "engine"
    modern = int(n.build.split(".")[0]) >= DUAL_RENDERER_BUILD
    if modern and not dry_run:
        return branch_release(n, root, verified, run, publishing=False)
    if not dry_run:
        check_public_sources(root, verified, run)
    if dry_run:
        snapshot = "<snapshot of the engine tree on the public main>"
        if modern:
            snapshot = "<published Dev snapshot>" if n.moves_main else (
                "<the public dev head, no new source>" if engine_source == "keep" else "<new snapshot on public dev>")
            print(f"would check: both branch histories and resume matching {release_branch(n)} targets only")
        if n.channel == "stable" and int(n.build) >= DUAL_RENDERER_BUILD:
            print("would check: published Dev engine tree, executable and installed archive files against Stable")
        print(f"would check: {n.channel} release tags of {COOP_REPO} (the gated range starts at the last published one"
              + ("; dev-" + n.build + " published on the project commit" if n.channel == "stable" else "") + ")")
    else:
        check_published_since(n, verified, run, root)
        for repo in (COOP_REPO, ENGINE_REPO):
            if must(run, ["git", "ls-remote", f"https://github.com/{ORG}/{repo}.git", f"refs/tags/{n.tag}"], root):
                raise Refused(f"{repo} already has the tag {n.tag}")
            latest = gh_json(run, root, f"repos/{ORG}/{repo}/releases/latest")
            (work / f"{repo}-stable-before.json").write_text(json.dumps(latest, ensure_ascii=False, indent=2), encoding="utf-8")
        public_main = public_engine_main(run, root, n.moves_main)
        tree = must(run, ["git", "rev-parse", "HEAD^{tree}"], engine)
        message = work / "engine-source.txt"
        message.write_text(f"{n.engine_title}\n\nSource tree: {verified['engine']}\n", encoding="utf-8")
        snapshot = must(run, ["git", "commit-tree", tree, "-p", public_main, "-F", str(message)], engine)
        (work / "source-targets.json").write_text(json.dumps({ENGINE_REPO: snapshot, COOP_REPO: verified["project"]}, indent=2),
                                                  encoding="utf-8")
    steps = draft_plan(n, verified, snapshot, root)
    for step in steps:
        print(("would run: " if dry_run else "run: ") + step.text())
        if not dry_run:
            must(run, step.args, pathlib.Path(step.cwd))
    if not dry_run:
        check_drafts(n, verified, run, root)
        print("draft: both drafts made; download them and check their SHA-256 against verified.json before publish")
    return steps


def publish(n: Names, root: pathlib.Path, run: Runner, dry_run: bool, engine_source: Optional[str] = None) -> list[Step]:
    work = root / n.work
    verified = load_verified(n, root, run, engine_source)
    if int(n.build.split(".")[0]) >= DUAL_RENDERER_BUILD and not dry_run:
        return branch_release(n, root, verified, run, publishing=True)
    steps = publish_plan(n, root)
    saved: dict[str, dict] = {}
    if dry_run:
        print("would check: both drafts (draft, " + ("prerelease" if n.prerelease else "not a prerelease")
              + ", the verified digests)" + ("; Stable's latest is the one draft saved" if n.prerelease else ""))
    else:
        check_drafts(n, verified, run, root)
        for repo in (ENGINE_REPO, COOP_REPO):
            path = work / f"{repo}-stable-before.json"
            if not path.is_file():
                raise Refused(f"no {n.work}/{path.name}: draft saves where Stable's latest points; run draft")
            saved[repo] = json.loads(path.read_text(encoding="utf-8"))
            if n.prerelease:
                now = gh_json(run, root, f"repos/{ORG}/{repo}/releases/latest")
                if now.get("id") != saved[repo].get("id"):
                    raise Refused(f"{repo}: Stable's latest is {now.get('tag_name')}, not {saved[repo].get('tag_name')} "
                                  "as at draft: find out who moved it before publishing")
    for step in steps:
        print(("would run: " if dry_run else "run: ") + step.text())
        if not dry_run:
            must(run, step.args, pathlib.Path(step.cwd))
    if not dry_run:
        for repo in (ENGINE_REPO, COOP_REPO):
            latest = gh_json(run, root, f"repos/{ORG}/{repo}/releases/latest")
            if n.prerelease and latest.get("id") != saved[repo].get("id"):
                raise Refused(f"{repo}: Stable's latest moved; it must stay {saved[repo].get('tag_name')}")
            if not n.prerelease and latest.get("tag_name") != n.tag:
                raise Refused(f"{repo}: latest is {latest.get('tag_name')}, not {n.tag}")
        targets = json.loads((work / "source-targets.json").read_text(encoding="utf-8")) \
            if (work / "source-targets.json").is_file() else {}
        for local, sha in ((root, verified["project"]), (root / "engine", targets.get(ENGINE_REPO))):
            if sha and not must(run, ["git", "tag", "--list", n.tag], local):
                must(run, ["git", "tag", n.tag, sha], local)  # the next verify gates from here
        print("publish: done; download the public assets and compare their SHA-256 with verified.json")
    return steps


def launcher_visibility(run: Runner, root: pathlib.Path, repo: str) -> Optional[str]:
    result = run(["gh", "api", "--hostname", "github.com", f"repos/{ORG}/{repo}", "--jq", ".visibility"], root)
    if result.returncode == 0:
        return (result.stdout or "").strip().upper()
    if "HTTP 404" in (result.stderr or ""):
        return None
    raise Refused(f"could not check {ORG}/{repo} visibility: {scrub((result.stderr or '')[-600:])}")


def require_private_launcher_source(run: Runner, root: pathlib.Path, *, allow_create: bool = False) -> None:
    source = f"{ORG}/{LAUNCHER_SOURCE_REPO}"
    visibility = launcher_visibility(run, root, LAUNCHER_SOURCE_REPO)
    if visibility is None and allow_create:
        must(run, ["gh", "repo", "create", source, "--private", "--description", "Private source for RayLink Launcher"], root)
        visibility = launcher_visibility(run, root, LAUNCHER_SOURCE_REPO)
    if visibility != "PRIVATE":
        raise Refused(f"the launcher source destination {source} must be PRIVATE")


def publish_launcher(run: Runner, root: pathlib.Path, launcher_root: pathlib.Path) -> None:
    if launcher_visibility(run, root, LAUNCHER_REPO) is None:
        must(run, ["gh", "repo", "create", f"{ORG}/{LAUNCHER_REPO}", "--public", "--description",
                   "RayLink Launcher - downloads, updates and support (proprietary application)"], root)
    must(run, ["npm.cmd" if sys.platform == "win32" else "npm", "run", "build"], launcher_root)
    must(run, ["powershell.exe", "-NoProfile", "-File", "scripts/build-release.ps1"], launcher_root)
    require_private_launcher_source(run, root)
    must(run, ["git", "push", f"https://github.com/{ORG}/{LAUNCHER_SOURCE_REPO}.git", "HEAD:refs/heads/main"], launcher_root)
    print(f"launcher release: upload only releases/v<VERSION>/RayLinkSetup.exe to {ORG}/{LAUNCHER_REPO}")


def stable_release(n: Names, root: pathlib.Path, run: Runner, since: Optional[str], exe: pathlib.Path,
                   archive: Optional[pathlib.Path] = None, since_override: bool = False, waiver: Optional[str] = None,
                   launcher_root: Optional[pathlib.Path] = None, *, stand: Optional[pathlib.Path] = None,
                   nvidia: bool = False) -> None:
    if n.channel != "stable":
        raise Refused("stable-release requires --channel stable")
    verify(n, root, since, exe, run, archive, since_override, waiver, stand=stand, nvidia=nvidia)
    if run(["gh", "auth", "status", "--hostname", "github.com"], root).returncode != 0:
        raise Refused("gh is not logged in to github.com: run gh auth login")
    must(run, ["gh", "auth", "setup-git", "--hostname", "github.com"], root)
    if launcher_root is not None:
        launcher_root = launcher_root.resolve()
        if not (launcher_root / "scripts" / "build-release.ps1").is_file():
            raise Refused("--launcher-root must name a launcher checkout with scripts/build-release.ps1")
        top = must(run, ["git", "rev-parse", "--show-toplevel"], launcher_root)
        if pathlib.Path(top).resolve() != launcher_root:
            raise Refused("--launcher-root must be the launcher repository root")
        require_private_launcher_source(run, root, allow_create=True)
    draft(n, root, run, dry_run=False)
    publish(n, root, run, dry_run=False)
    if launcher_root is not None:
        try:
            publish_launcher(run, root, launcher_root)
        except Refused as error:
            raise Refused(f"{n.tag} is published for Coop and Engine. Launcher: {error}") from error


def prepare(n: Names, root: pathlib.Path) -> pathlib.Path:
    work = root / n.work
    work.mkdir(parents=True, exist_ok=True)
    (work / "release.json").write_text(json.dumps(asdict(n), ensure_ascii=False, indent=2), encoding="utf-8")
    for notes in NOTES:
        path = work / notes
        if not path.exists():
            path.write_text("", encoding="utf-8")
    print(f"prepare: {n.work}/release.json; write {n.work}/notes-coop.md and notes-engine.md (what the player sees, "
          f"no line about checks, no slogans); then tools/package.ps1, then verify")
    return work


def main(argv: Optional[Sequence[str]] = None, run: Runner = default_runner, root: pathlib.Path = ROOT) -> int:
    import check_gates

    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--channel", required=True, choices=["stable", "dev"])
    ap.add_argument("--build", required=True, help="57, or 42.1 for a dev point build")
    ap.add_argument("--title", help="the release's title after the build name")
    ap.add_argument("--since", help="the previous release tag (default: the last release tag of the channel)")
    ap.add_argument("--since-override", action="store_true",
                    help="gate from an older --since than the last release tag of the channel: widens the gated range "
                         "(an ancestor of that tag only; printed, recorded)")
    ap.add_argument("--stand", type=pathlib.Path, default=check_gates.DEFAULT_STAND, help="the stand whose marks count")
    ap.add_argument("--exe", type=pathlib.Path, help="the exe being released (defaults to the selected stand's exe)")
    ap.add_argument("--owner-waiver", metavar="ROW",
                    help="verify: the owner's decision row of TZ.md (Р24) that waives the stand and tests marks; the "
                         "layers and the exe built from engine HEAD still decide (printed, recorded in verified.json)")
    ap.add_argument("--nvidia", action="store_true", help="verify or stable-release: require the NVIDIA-enabled DX12 package")
    ap.add_argument("--archive", help="the package (default releases/anomaly-coop-<version>.zip)")
    ap.add_argument("--engine-source", choices=["keep"],
                    help="dev only, verify/draft/publish: do not push a new Engine source snapshot; tag the public dev head")
    ap.add_argument("--dry-run", action="store_true", help="draft/publish: print the commands, run only local git reads")
    ap.add_argument("--launcher-root", type=pathlib.Path, help="stable-release: also build the launcher and push its private source")
    ap.add_argument("command", choices=["prepare", "verify", "draft", "publish", "stable-release"])
    args = ap.parse_args(argv)
    exe = args.exe or check_gates.stand_exe(args.stand)
    try:
        n = names_for(args.channel, args.build, args.title)
        if args.nvidia and args.command not in ("verify", "stable-release"):
            raise Refused("--nvidia selects the package at verification. Draft and publish use the verified bytes.")
        if args.engine_source and (args.channel != "dev" or args.command not in ("verify", "draft", "publish")):
            raise Refused("--engine-source keep exists only for --channel dev with verify, draft or publish")
        if args.since_override and not args.since:
            raise Refused("--since-override needs --since")
        if args.launcher_root is not None and args.command != "stable-release":
            raise Refused("--launcher-root requires stable-release")
        if args.command == "stable-release" and args.dry_run:
            raise Refused("stable-release needs a live release; use draft and publish for --dry-run")
        archive = pathlib.Path(args.archive) if args.archive else None
        if args.command == "prepare":
            prepare(n, root)
        elif args.command == "verify":
            verify(n, root, args.since, exe, run, archive, args.since_override, args.owner_waiver, stand=args.stand,
                   nvidia=args.nvidia, engine_source=args.engine_source)
        elif args.command == "draft":
            draft(n, root, run, args.dry_run, args.engine_source)
        elif args.command == "publish":
            publish(n, root, run, args.dry_run, args.engine_source)
        else:
            stable_release(n, root, run, args.since, exe, archive, args.since_override,
                           args.owner_waiver, args.launcher_root, stand=args.stand, nvidia=args.nvidia)
    except (Refused, OSError, json.JSONDecodeError) as error:
        print(f"release: refused: {scrub(str(error))}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
