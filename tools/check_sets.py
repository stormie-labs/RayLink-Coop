"""Guard: the folders of the script sets say where each of our files is installed, and they do not lie.

  python -I tools/check_sets.py [--root DIR] [--sets PATH] [--allow PATH]
                                [--write-baseline [--reset-ceiling]] [--table PATH] [--check-table PATH]

Nobody keeps a ledger of which mod is installed where by hand: the folder a file lies in is the set it is installed with.
tools/sets.txt declares the sets once (a name, its kind, its folder, and for a build of mods the provider map that
tools/build_scan.py writes from the build's Mod Organizer 2 instance). What a folder cannot say (which mods a file serves,
which stock scripts a build replaces) comes from the maps; this check proves the folders agree with them:

  S1  a file in a build's set serves only mods of that build (stock scripts are free); a file in the anomaly set serves
      no mod at all (it holds joints with stock scripts)
  S2  a file in the common set that serves mods serves mods present in at least two declared builds: common means it
      applies in several builds. A mod of one build makes the file belong to that build's set
  S3  one mod - one adapter (coop_mods_*.script): a mod served by several adapters, an adapter serving several mods
  S4  a stock joint: one of our scripts attaches to a stock script that a build replaces with a mod's version, so it
      cannot be installed into that build as it is. Listed per build in the table; an error for a file of the anomaly set
  S5  every coop_mods_*.script, coop_compat_*.ltx and coop_content_*.ltx of a gamedata* folder lies in exactly one
      declared set, and no two files of the sets share a name (the launcher would install one over the other). A content
      declaration (which files of a mod other players may have differently, docs/COOP_API.md) names files, not scripts
      of mods: S1-S4 do not read it

Which mods a file serves: the scripts of the provider maps it names, compared without case. A Lua file names a script by
the script argument or the table of a coop_mods_core.wrap call, a module lookup (mod("x"), module("x"), rawget(_G, "x"),
_G["x"], _G.x), a patch (x.f = ..., function x.f(...), rawset(x, ...)), also through a local bound to the module
(`local m = core.mod("x")`, `local m = rawget(_G, "x") or x`), a global module reference in code (x.f, x:f, x as a value;
not a field, not a key, not a name the file declares as its own local, parameter or function), or a string whose head is
the name ("x", "x.f": wrap labels and dispatch tables). Comments and bare words of prose never count. A compat
declaration names the script of a key (`x = owner`, `event@x = owner`, `x.fn = ...`). S1 and S2 hold for every .script
and .ltx of a set; a script that is neither an adapter nor a declaration counts only by wrap, lookup and patch. A served mod is the provider of a
named script that is "new" in a build's map; a named "stock" script is a stock joint (S4 counts only the attaching forms:
wrap, patch, and a file of ours named like it; calling a replaced stock script is not attaching to it).

Libraries (tools/builds/libraries.txt: a script and the reason, one per line) are scripts many mods call and no mod
owns, such as a settings menu or a timer: a file that names one serves no mod by it for S2 and S3 (a bridge to it stays
common, a feature adapter calling it keeps one mod). S1 and S4 count them as before.

Today's S1-S3 violations are the baseline tools/sets_allow.txt (rule|path|what|count, the format of
tools/layers_allow.txt): it only shrinks. A violation not in it fails, and so does a row no longer found. S4 in the anomaly
set and S5 are never baselined. --write-baseline rewrites it from the tree and refuses new rows unless --reset-ceiling
(the lead, after review). --table writes docs/MODS.md, the readable table generated from the same model; --check-table
fails when the committed table differs from a fresh one. Exit 0 when clean, 1 on a violation or a bad input.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, Optional, Sequence

# -I omits the script directory and ignores PYTHONDONTWRITEBYTECODE.
if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_layers as layers  # noqa: E402  (the Lua tokenizer, the patch forms and the allow-list format)

ROOT = Path(__file__).resolve().parent.parent
KINDS = ("common", "anomaly", "build")
BASELINED = ("S1", "S2", "S3")
TABLE_COMMAND = r"python -I tools\check_sets.py --table docs\MODS.md"
LIBRARIES = "tools/builds/libraries.txt"
ADAPTER = re.compile(r"coop_mods_\w+\.script", re.I)
DECLARATION = re.compile(r"coop_compat_\w+\.ltx", re.I)
CONTENT = re.compile(r"coop_content_\w+\.ltx", re.I)
# the forms of naming, strongest first; S4 counts only the attaching ones
HOW = ("file", "wrap", "patch", "lookup", "global", "string", "ltx")
ATTACH = frozenset({"file", "wrap", "patch"})
# a script that is not an adapter or a declaration serves a mod only by these forms: a plain call or a string in
# shared code is not an attachment, and counting it would list every caller of a mod's function
SERVE_SCRIPT = frozenset({"wrap", "patch", "lookup"})

IDENT = re.compile(r"[A-Za-z_]\w*")
WRAP_CALL = re.compile(r"(?<![\w])wrap\s*\(")
LOOKUPS = (
    re.compile(r"(?<![\w])(?:mod|module)\s*\(\s*([\"'])([A-Za-z_]\w*)\1\s*\)"),
    re.compile(r"\brawget\s*\(\s*_G\s*,\s*([\"'])([A-Za-z_]\w*)\1"),
    re.compile(r"\b_G\s*\[\s*([\"'])([A-Za-z_]\w*)\1\s*\]"),
)
G_FIELD = re.compile(r"\b_G\s*\.\s*([A-Za-z_]\w*)")
STRING_HEAD = re.compile(r"([A-Za-z_]\w*)(?:[.:][A-Za-z_][\w.:]*)?")
LONG_STRING = re.compile(r"\[(=*)\[.*?\]\1\]", re.S)
LOCAL_FUNCTION = re.compile(r"\blocal\s+function\s+([A-Za-z_]\w*)")
LOCAL_NAMES = re.compile(r"\blocal\s+(?!function\b)([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)")
FUNCTION_HEAD = re.compile(r"\bfunction\b\s*([A-Za-z_][\w.:]*)?\s*\(([^)]*)\)")
FOR_NAMES = re.compile(r"\bfor\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*(?:=|in\b)")
LOCAL_ALIAS = re.compile(r"\blocal\s+([A-Za-z_]\w*)\s*=\s*([^\n;]*)")
BARE_MODULE = re.compile(r"\s*([A-Za-z_]\w*)\s*(?:$|or\b|;)")
LTX_KEY =re.compile(r"\s*([^=;\[\]\s][^=;]*?)\s*(?:=|$)")


class SetsError(Exception):
    pass


@dataclass(frozen=True)
class SetDecl:
    name: str
    kind: str
    folder: str
    map_path: str = ""


class MapRow(NamedTuple):
    script: str
    mod: str
    stock: bool
    others: tuple[str, ...]


@dataclass
class Build:
    decl: SetDecl
    rows: dict[str, MapRow]

    @property
    def name(self) -> str:
        return self.decl.name

    def new(self, script: str) -> Optional[str]:
        row = self.rows.get(script)
        return row.mod if row and not row.stock else None

    def replaces(self, script: str) -> Optional[str]:
        row = self.rows.get(script)
        return row.mod if row and row.stock else None


@dataclass
class Item:
    path: str           # posix, relative to the root
    set: SetDecl
    kind: str           # "adapter" | "declaration" | "content" | "script"
    names: dict[str, str] = field(default_factory=dict)  # lower-case script -> the strongest form that names it

    @property
    def file(self) -> str:
        return self.path.rsplit("/", 1)[-1]


class Finding(NamedTuple):
    rule: str
    path: str
    what: str


# ---- inputs -------------------------------------------------------------------------------------------------------

def parse_sets(text: str) -> list[SetDecl]:
    """Rows `<name> <kind> <folder> [<provider map>]`; a build names its map, other kinds do not."""
    sets: list[SetDecl] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        fields = line.split()
        if len(fields) not in (3, 4) or fields[1] not in KINDS or not re.fullmatch(r"[\w-]+", fields[0]):
            raise SetsError(f"sets.txt line {number}: expected '<name> <{'|'.join(KINDS)}> <folder> [<map>]', "
                            f"got {raw!r}")
        name, kind, folder = fields[0], fields[1], fields[2].replace("\\", "/").strip("/")
        map_path = fields[3].replace("\\", "/") if len(fields) == 4 else ""
        if (kind == "build") != bool(map_path):
            raise SetsError(f"sets.txt line {number}: a build set names its provider map, other sets do not: {raw!r}")
        if kind != "build" and any(s.kind == kind for s in sets):
            raise SetsError(f"sets.txt line {number}: a second {kind} set: {raw!r}")
        for other in sets:
            if other.name == name:
                raise SetsError(f"sets.txt line {number}: set {name} declared twice")
            a, b = other.folder.casefold() + "/", folder.casefold() + "/"
            if a.startswith(b) or b.startswith(a):
                raise SetsError(f"sets.txt line {number}: folder {folder} overlaps the folder of set {other.name}")
        sets.append(SetDecl(name, kind, folder, map_path))
    return sets


def parse_map(text: str, label: str) -> dict[str, MapRow]:
    rows: dict[str, MapRow] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split(" | ")
        if (len(parts) != 4 or not parts[0].startswith("script ") or parts[2] not in ("new", "stock")
                or not parts[1].strip()):
            raise SetsError(f"{label} line {number}: expected 'script <name> | <mod> | new|stock | <others>', got {raw!r}")
        script = parts[0][len("script "):].strip().casefold()
        if script in rows:
            raise SetsError(f"{label} line {number}: script {script} listed twice")
        others = tuple(o.strip() for o in parts[3].split("; ") if o.strip())
        rows[script] = MapRow(script, parts[1].strip(), parts[2] == "stock", others)
    return rows


def parse_libraries(text: str, known: set[str]) -> dict[str, str]:
    """Rows `<script> <reason>`: the script is in a provider map, the reason says why no mod owns it."""
    out: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        fields = line.split(None, 1)
        script = fields[0].casefold()
        if len(fields) != 2:
            raise SetsError(f"libraries.txt line {number}: expected '<script> <why it is a library>', got {raw!r}")
        if script not in known:
            raise SetsError(f"libraries.txt line {number}: {fields[0]} is in no provider map")
        if script in out:
            raise SetsError(f"libraries.txt line {number}: {fields[0]} listed twice")
        out[script] = fields[1].strip()
    return out


# ---- what a file names --------------------------------------------------------------------------------------------

def call_args(text: str, open_paren: int) -> list[str]:
    """The top-level arguments of the call whose '(' is at open_paren (strings and nested brackets skipped)."""
    args: list[str] = []
    depth = 0
    start = open_paren + 1
    i = start
    while i < len(text):
        ch = text[i]
        if ch in "\"'":
            m = layers.LUA_STRING.match(text, i)
            i = m.end() if m else i + 1
            continue
        if ch == "[":
            m = LONG_STRING.match(text, i)
            if m:
                i = m.end()
                continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                args.append(text[start:i].strip())
                return args
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    return args


def string_value(arg: str) -> Optional[str]:
    m = layers.LUA_STRING.fullmatch(arg)
    return arg[1:-1] if m else None


def declared_names(code: str) -> set[str]:
    """Names the file binds itself (locals, parameters, loop variables, its own global functions): never a module."""
    names = set(LOCAL_FUNCTION.findall(code))
    for group in LOCAL_NAMES.findall(code) + FOR_NAMES.findall(code):
        names.update(n.strip() for n in group.split(","))
    for head, params in FUNCTION_HEAD.findall(code):
        if head and not re.search(r"[.:]", head):
            names.add(head)
        names.update(p.strip() for p in params.split(",") if IDENT.fullmatch(p.strip()))
    return names


def looked_up(expr: str) -> Optional[str]:
    """The script a lookup names: mod("x"), module("x"), rawget(_G, "x"), _G["x"], _G.x."""
    for rx in LOOKUPS:
        m = rx.search(expr)
        if m:
            return m.group(2)
    m = G_FIELD.search(expr)
    return m.group(1) if m else None


def aliases(kept: str, known: set[str]) -> dict[str, str]:
    """Locals bound to a module: `local m = core.mod("x")`, `local m = rawget(_G, "x") or x`, `local m = x`."""
    out: dict[str, str] = {}
    for m in LOCAL_ALIAS.finditer(kept):
        target = looked_up(m.group(2))
        if target is None:
            bare = BARE_MODULE.match(m.group(2))
            target = bare.group(1) if bare else None
        if target is not None and target.casefold() in known:
            out[m.group(1)] = target
    return out


def add(names: dict[str, str], script: str, how: str, known: set[str]) -> None:
    script = script.casefold()
    if script in known and (script not in names or HOW.index(how) < HOW.index(names[script])):
        names[script] = how


def lua_names(raw: str, known: set[str]) -> dict[str, str]:
    code, kept = layers.strip_both(raw, layers.LUA_TOKENS, "--")
    names: dict[str, str] = {}
    alias = aliases(kept, known)
    for m in WRAP_CALL.finditer(kept):
        args = call_args(kept, m.end() - 1)
        if len(args) >= 5 and (value := string_value(args[4])) is not None:
            add(names, value, "wrap", known)
        if args:
            target = looked_up(args[0])
            if target is None and IDENT.fullmatch(args[0]):
                target = alias.get(args[0], args[0])
            if target is not None:
                add(names, target, "wrap", known)
    for rx in LOOKUPS:
        for m in rx.finditer(kept):
            add(names, m.group(2), "lookup", known)
    for m in G_FIELD.finditer(code):
        add(names, m.group(1), "lookup", known)
    own = declared_names(code)
    for rx in (layers.LUA_PATCH, layers.LUA_PATCH_FN, layers.LUA_RAWSET):
        for m in rx.finditer(code):
            target = alias.get(m.group(1)) or (m.group(1) if m.group(1) not in own else None)
            if target is not None:
                add(names, target, "patch", known)
    for m in IDENT.finditer(code):
        word = m.group(0)
        if word.casefold() not in known or word in own:
            continue
        before = code[:m.start()].rstrip()
        if before.endswith((".", ":")) and not before.endswith(".."):
            continue  # a field of something else
        after = code[m.end():].lstrip()
        if after.startswith("=") and not after.startswith("=="):
            continue  # an assignment of a global of ours or a table key
        add(names, word, "global", known)
    for m in layers.LUA_STRING.finditer(kept):
        head = STRING_HEAD.fullmatch(m.group(0)[1:-1])
        if head:
            add(names, head.group(1), "string", known)
    return names


def ltx_names(raw: str, known: set[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    for line in raw.splitlines():
        line = line.split(";", 1)[0]
        if not line.strip() or line.strip().startswith("["):
            continue
        m = LTX_KEY.match(line)
        if not m:
            continue
        key = m.group(1).rsplit("@", 1)[-1]
        head = IDENT.match(key.strip())
        if head:
            add(names, head.group(0), "ltx", known)
    return names


# ---- the model ----------------------------------------------------------------------------------------------------

@dataclass
class Model:
    sets: list[SetDecl]
    builds: list[Build]
    items: list[Item]
    stray: list[str]            # S5: adapters and declarations outside every declared set
    libraries: dict[str, str] = field(default_factory=dict)  # lower-case library script -> why it is one

    def set_of(self, name: str) -> Optional[SetDecl]:
        return next((s for s in self.sets if s.name == name), None)


def walk_files(folder: Path) -> list[Path]:
    found = []
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        found.extend(Path(base) / name for name in sorted(files))
    return found


def build_model(root: Path, sets: list[SetDecl]) -> Model:
    builds = []
    for decl in sets:
        if decl.kind != "build":
            continue
        path = root / decl.map_path
        if not path.is_file():
            raise SetsError(f"missing provider map of set {decl.name}: {decl.map_path}")
        builds.append(Build(decl, parse_map(path.read_bytes().decode("utf-8"), decl.map_path)))
    known = set().union(*(b.rows for b in builds)) if builds else set()
    stock_names = set().union(*({s for s, r in b.rows.items() if r.stock} for b in builds)) if builds else set()
    items: list[Item] = []
    for decl in sets:
        folder = root / decl.folder
        if not folder.is_dir():
            continue  # declared ahead of its folder
        for path in walk_files(folder):
            rel = path.relative_to(root).as_posix()
            name = path.name
            if DECLARATION.fullmatch(name):
                item = Item(rel, decl, "declaration", ltx_names(layers.read_source(path), known))
            elif CONTENT.fullmatch(name):
                item = Item(rel, decl, "content")
            elif name.casefold().endswith(".script"):
                kind = "adapter" if ADAPTER.fullmatch(name) else "script"
                item = Item(rel, decl, kind, lua_names(layers.read_source(path), known))
                stem = name[:-len(".script")].casefold()
                if stem in stock_names:
                    item.names[stem] = "file"
            else:
                continue
            items.append(item)
    inside = {s.folder.casefold() + "/" for s in sets}
    stray = []
    candidates = [root / "engine" / "gamedata"] + sorted(p for p in root.iterdir()
                                                          if p.is_dir() and p.name.casefold().startswith("gamedata"))
    for folder in candidates:
        if not folder.is_dir():
            continue
        for path in walk_files(folder):
            if ADAPTER.fullmatch(path.name) or DECLARATION.fullmatch(path.name) or CONTENT.fullmatch(path.name):
                rel = path.relative_to(root).as_posix()
                if not any(rel.casefold().startswith(prefix) for prefix in inside):
                    stray.append(rel)
    libraries_path = root / LIBRARIES
    libraries = parse_libraries(libraries_path.read_bytes().decode("utf-8"), known) if libraries_path.is_file() else {}
    return Model(sets, builds, items, stray, libraries)


def served(model: Model, item: Item, libraries: bool = True) -> dict[str, dict[str, set[str]]]:
    """build -> mod -> the scripts of it the file names; libraries=False leaves the library scripts out."""
    out: dict[str, dict[str, set[str]]] = {}
    for build in model.builds:
        for script, how in item.names.items():
            if item.kind == "script" and how not in SERVE_SCRIPT:
                continue
            if not libraries and script in model.libraries:
                continue
            mod = build.new(script)
            if mod is not None:
                out.setdefault(build.name, {}).setdefault(mod, set()).add(script)
    return out


def joints(model: Model, item: Item) -> dict[str, list[tuple[str, str, str]]]:
    """build -> (stock script, the mod that replaces it, how) the file attaches to."""
    out: dict[str, list[tuple[str, str, str]]] = {}
    for build in model.builds:
        for script, how in sorted(item.names.items()):
            mod = build.replaces(script)
            if mod is not None and how in ATTACH:
                out.setdefault(build.name, []).append((script, mod, how))
    return out


def installed_into(model: Model, item: Item, build: Build) -> bool:
    return item.set.kind in ("common", "anomaly") or item.set.name == build.name


def findings(model: Model) -> list[Finding]:
    out: list[Finding] = []
    new_in: dict[str, set[str]] = defaultdict(set)  # script -> builds where a mod provides it
    for build in model.builds:
        for script, row in build.rows.items():
            if not row.stock:
                new_in[script].add(build.name)
    # S1 and S2 hold for every file of a set; S3 is about adapters only; a library serves no mod for S2 and S3
    serving = model.items
    by_item = {i.path: served(model, i) for i in serving}
    no_library = {i.path: served(model, i, libraries=False) for i in serving}
    for item in serving:
        mods = by_item[item.path]
        if item.set.kind == "build":
            own = next(b for b in model.builds if b.name == item.set.name)
            for build_name, per_mod in sorted(mods.items()):
                if build_name == own.name:
                    continue
                for mod, scripts in sorted(per_mod.items()):
                    if not any(s in own.rows for s in scripts):
                        out.append(Finding("S1", item.path, f"{build_name}: {mod}"))
        elif item.set.kind == "anomaly":
            for build_name, per_mod in sorted(mods.items()):
                for mod in sorted(per_mod):
                    out.append(Finding("S1", item.path, f"{build_name}: {mod}"))
        else:
            for build_name, per_mod in sorted(no_library[item.path].items()):
                for mod, scripts in sorted(per_mod.items()):
                    if not any(len(new_in[s]) >= 2 for s in scripts):
                        out.append(Finding("S2", item.path, f"{build_name}: {mod} (belongs to set {build_name})"))
    for build in model.builds:
        adapters_of: dict[str, list[str]] = defaultdict(list)
        mods_of: dict[str, list[str]] = {}
        for item in serving:
            if item.kind != "adapter" or not installed_into(model, item, build):
                continue
            mods = sorted(no_library[item.path].get(build.name, {}))
            mods_of[item.path] = mods
            for mod in mods:
                adapters_of[mod].append(item.path)
        for mod, paths in sorted(adapters_of.items()):
            if len(paths) > 1:
                out.extend(Finding("S3", path, f"shared {build.name}: {mod}") for path in paths)
        for path, mods in sorted(mods_of.items()):
            if len(mods) > 1:
                out.extend(Finding("S3", path, f"several {build.name}: {mod}") for mod in mods)
    for item in model.items:
        if item.set.kind != "anomaly":
            continue
        for build_name, rows in sorted(joints(model, item).items()):
            for script, mod, how in rows:
                out.append(Finding("S4", item.path, f"{build_name} replaces {script} with {mod} ({how})"))
    for path in model.stray:
        out.append(Finding("S5", path, "outside every declared set (tools/sets.txt)"))
    by_name: dict[str, list[Item]] = defaultdict(list)
    for item in model.items:
        if item.kind in ("adapter", "declaration", "content"):
            by_name[item.file.casefold()].append(item)
    for items in by_name.values():
        if len(items) > 1:
            others = ", ".join(i.path for i in items)
            out.extend(Finding("S5", i.path, f"the same name in several places: {others}") for i in items)
    return sorted(set(out))


# ---- baseline -----------------------------------------------------------------------------------------------------

def format_baseline(found: Sequence[Finding]) -> str:
    rows = sorted(f"{f.rule}|{f.path}|{f.what}|1" for f in found if f.rule in BASELINED)
    return (
        f"# ceiling: {len(rows)}\n"
        "# Today's violations of the set rules S1-S3 (tools/check_sets.py, generated: python -I tools\\check_sets.py\n"
        "# --write-baseline). rule|path|what|count. It only shrinks: moving an adapter to its set deletes its rows and\n"
        "# lowers the ceiling in the same commit; a new row needs --reset-ceiling (the lead, after review).\n"
        + "".join(r + "\n" for r in rows)
    )


# ---- the table for people -----------------------------------------------------------------------------------------

def cell(text: str) -> str:
    return text.replace("|", "\\|")


def order(text: str) -> tuple[str, str]:
    return (text.casefold(), text)


def render_table(model: Model) -> str:
    serving = model.items
    by_item = {i.path: served(model, i) for i in serving}
    found = findings(model)
    misplaced: set[tuple[str, str]] = set()  # (build, mod) served from the common set by a mod of one build
    for f in found:
        if f.rule == "S2":
            build_name, rest = f.what.split(": ", 1)
            misplaced.add((build_name, rest.rsplit(" (belongs to set ", 1)[0]))
    builds_of_mod: dict[str, set[str]] = defaultdict(set)
    for build in model.builds:
        for row in build.rows.values():
            builds_of_mod[row.mod].add(build.name)
            for other in row.others:
                builds_of_mod[other].add(build.name)
    per_mod: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))  # mod -> build -> paths
    for item in serving:
        for build_name, mods in by_item[item.path].items():
            for mod in mods:
                per_mod[mod][build_name].add(item.path)
    adapters_per_mod: dict[tuple[str, str], int] = {}
    mods_per_adapter: dict[tuple[str, str], int] = defaultdict(int)
    for f in found:
        if f.rule == "S3" and f.what.startswith("shared "):
            build_name, mod = f.what[len("shared "):].split(": ", 1)
            adapters_per_mod[(build_name, mod)] = adapters_per_mod.get((build_name, mod), 0) + 1
        elif f.rule == "S3":
            build_name = f.what[len("several "):].split(": ", 1)[0]
            mods_per_adapter[(f.path, build_name)] += 1
    lines = [
        f"> Сгенерировано командой `{TABLE_COMMAND}`. Руками не править: меняются папки наборов, "
        "`tools/sets.txt` и карты сборок `tools/builds/`, потом таблица генерируется заново.",
        "",
        "# Какой мод где обслуживается",
        "",
        "Где лежит файл — туда он и ставится. Папка набора и есть запись «куда установлено»; карты сборок "
        "(`tools/builds/*.txt`, их пишет `tools/build_scan.py` по экземпляру Mod Organizer 2) говорят, какой мод "
        "даёт каждый скрипт. `tools/check_sets.py` проверяет, что папки не врут (правила S1–S5 в его заголовке).",
        "",
        "Слова: «набор» — папка с нашими файлами: общая для всех сборок или своя у одной сборки; «адаптер» — наш файл "
        "`coop_mods_*.script`, который подключает один мод к коопу; «карта сборки» — список «скрипт → мод, который "
        "его даёт».",
        "",
        "Замечания в последнем столбце — долги: проверка их помнит и не даёт добавить новые.",
        "",
        "- **S2** — файл лежит в общей папке, а мод, с которым он работает, есть только в одной сборке. Место такого "
        "файла — в папке этой сборки. Общим он станет, когда мод появится во второй сборке.",
        "- **S3** — нарушено правило «один мод — один адаптер»: с модом работают несколько адаптеров, либо один "
        "адаптер работает сразу с несколькими модами.",
        "",
        "## Наборы",
        "",
        "| Набор | Папка | Что ставит |",
        "|---|---|---|",
    ]
    what = {"common": "во все сборки", "anomaly": "стыки со стоковыми скриптами Anomaly",
            "build": "только в свою сборку"}
    for decl in model.sets:
        tail = f" (карта `{decl.map_path}`)" if decl.map_path else ""
        lines.append(f"| {decl.name} | `{decl.folder}/` | {what[decl.kind]}{tail} |")
    lines += ["", "## Моды и наши файлы", "",
              "| Мод | Сборки | Наши файлы | Набор (папка) | Замечание |", "|---|---|---|---|---|"]
    for mod in sorted(per_mod, key=order):
        builds = per_mod[mod]
        paths = sorted(set().union(*builds.values()), key=order)
        files = ", ".join(f"`{p.rsplit('/', 1)[-1]}`" for p in paths)
        folders = ", ".join(sorted({f"{i.set.name} (`{i.set.folder}/`)" for i in serving if i.path in paths},
                                   key=order))
        remarks = []
        for build_name in sorted(builds):
            if (build_name, mod) in misplaced:
                remarks.append(f"S2: лежит в общем наборе, а мод есть только в сборке {build_name} — место в наборе "
                               f"{build_name}")
            n = adapters_per_mod.get((build_name, mod), 0)
            if n > 1:
                remarks.append(f"S3: адаптеров у мода — {n}")
        for p in paths:
            for build_name in sorted(builds):
                k = mods_per_adapter.get((p, build_name), 0)
                if k > 1:
                    remarks.append(f"S3: `{p.rsplit('/', 1)[-1]}` обслуживает модов — {k}")
        in_builds = ", ".join(sorted(builds_of_mod.get(mod, set()) | set(builds), key=order))
        lines.append(f"| {cell(mod)} | {in_builds} | {files} | {folders} | {cell('; '.join(dict.fromkeys(remarks)))} |")
    if model.libraries:
        lines += ["", "## Библиотеки", "",
                  f"Скрипты, которые зовут многие моды и не делает своим ни один (`{LIBRARIES}`): файл, который их "
                  "называет, не обслуживает этим мода для S2 и S3.", "",
                  "| Скрипт | Мод, который его даёт | Почему библиотека |", "|---|---|---|"]
        for script in sorted(model.libraries, key=order):
            providers = sorted({b.rows[script].mod for b in model.builds if script in b.rows}, key=order)
            lines.append(f"| `{script}` | {cell(', '.join(providers))} | {cell(model.libraries[script])} |")
    lines += ["", "## Наши файлы, которые не обслуживают ни одного мода", "",
              "Адаптеры и объявления, в которых нет имени ни одного скрипта мода из карт сборок.", "",
              "| Файл | Набор (папка) | Стыки со стоковыми скриптами, которые заменяет сборка |", "|---|---|---|"]
    for item in sorted(serving, key=lambda i: order(i.path)):
        if item.kind != "script" and not by_item[item.path]:
            stock = "; ".join(f"{b}: " + ", ".join(f"`{s}`" for s, _, _ in rows)
                              for b, rows in sorted(joints(model, item).items()))
            lines.append(f"| `{item.path}` | {item.set.name} (`{item.set.folder}/`) | {stock or '—'} |")
    for build in model.builds:
        lines += ["", f"## Сборка {build.name}: стоковые скрипты, которые она заменяет, и наши стыки с ними", "",
                  f"Наш скрипт крепится к стоковому скрипту, а сборка {build.name} ставит вместо него версию мода: "
                  "в эту сборку такой файл как есть не ставится (S4).", "",
                  "| Стоковый скрипт | Мод сборки, который его заменяет | Наш скрипт | Как крепится | Набор |",
                  "|---|---|---|---|---|"]
        rows = []
        for item in model.items:
            if not installed_into(model, item, build):
                continue
            for script, mod, how in joints(model, item).get(build.name, []):
                rows.append((script, mod, item.path, how, item.set.name))
        for script, mod, path, how, set_name in sorted(rows, key=lambda r: (order(r[0]), order(r[2]))):
            lines.append(f"| `{script}` | {cell(mod)} | `{path}` | {how} | {set_name} |")
        if not rows:
            lines.append("| — | — | — | — | — |")
    lines += ["", "## Счёт по сборкам", "",
              "| Сборка | Модов со скриптами | Модов, чей скрипт работает | Скриптов | Из них заменяют стоковые | "
              "Модов, которым служат наши файлы |",
              "|---|---|---|---|---|---|"]
    for build in model.builds:
        carrying = {r.mod for r in build.rows.values()} | {o for r in build.rows.values() for o in r.others}
        providing = {r.mod for r in build.rows.values()}
        ours = {mod for path in by_item for mod in by_item[path].get(build.name, {})}
        stock = sum(r.stock for r in build.rows.values())
        lines.append(f"| {build.name} | {len(carrying)} | {len(providing)} | {len(build.rows)} | {stock} | {len(ours)} |")
    lines += ["", "Как читать: «мод обслуживает файл» — файл называет скрипт этого мода (аргумент script вызова "
              "`coop_mods_core.wrap`, поиск модуля `mod(\"x\")`, обращение к модулю `x.f`, строку `\"x.f\"`, ключ объявления "
              "`событие@x`). Голое слово в комментарии не считается.", ""]
    return "\n".join(lines)


# ---- main ---------------------------------------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--root", default=str(ROOT), help="repository root (default: this repository)")
    ap.add_argument("--sets", help="sets.txt (default <root>/tools/sets.txt)")
    ap.add_argument("--allow", help="the baseline (default <root>/tools/sets_allow.txt)")
    ap.add_argument("--write-baseline", action="store_true", help="rewrite the baseline from the tree")
    ap.add_argument("--reset-ceiling", action="store_true", help="with --write-baseline: accept new rows (the lead)")
    ap.add_argument("--table", help="write the table for people (docs/MODS.md)")
    ap.add_argument("--check-table", help="fail when this committed table differs from a fresh one")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    sets_path = Path(args.sets) if args.sets else root / "tools" / "sets.txt"
    allow_path = Path(args.allow) if args.allow else root / "tools" / "sets_allow.txt"
    try:
        if not sets_path.is_file():
            raise SetsError(f"missing input file sets.txt: {sets_path}")
        model = build_model(root, parse_sets(sets_path.read_text(encoding="utf-8")))
        if allow_path.is_file():
            ceiling, allowed = layers.parse_allow(allow_path.read_text(encoding="utf-8"))
        elif args.write_baseline:
            ceiling, allowed = None, {}
        else:
            raise SetsError(f"missing input file sets_allow.txt: {allow_path}")
    except (OSError, UnicodeError, SetsError, layers.InputError) as error:
        print(f"check_sets: {error}")
        return 1

    found = findings(model)
    debts = [f for f in found if f.rule in BASELINED]
    keys = {(f.rule, f.path, f.what) for f in debts}
    new = sorted(k for k in keys if k not in allowed)
    stale = sorted(k for k in allowed if k not in keys)

    if args.write_baseline:
        if new and allow_path.is_file() and not args.reset_ceiling:
            for k in new:
                print(f"new: {'|'.join(k)}")
            print(f"check_sets: refusing --write-baseline: {len(new)} new row(s). The baseline only shrinks: move the "
                  "file to its set, or (the lead, after review) add --reset-ceiling")
            return 1
        allow_path.write_text(format_baseline(debts), encoding="utf-8", newline="\n")
        print(f"check_sets: wrote {allow_path} ({len(debts)} rows)")
        allowed = {k: 1 for k in keys}
        ceiling, new, stale = len(keys), [], []

    if args.table:
        table = Path(args.table)
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text(render_table(model), encoding="utf-8", newline="\n")
        print(f"check_sets: wrote {table}")

    failures = [f"{f.path}: [{f.rule}] {f.what}" for f in found if f.rule not in BASELINED]
    failures += [f"{path}: [{rule}] {what_} (new: not in the baseline)" for rule, path, what_ in new]
    failures += [f"{path}: [{rule}] {what_} (stale baseline row: delete it, python -I tools\\check_sets.py "
                 "--write-baseline)" for rule, path, what_ in stale]
    if ceiling is not None and sum(allowed.values()) > ceiling:
        failures.append(f"sets_allow.txt: the rows add up to {sum(allowed.values())}, above the ceiling {ceiling}")
    if args.check_table:
        committed = Path(args.check_table)
        # a checkout with core.autocrlf carries the same table with CRLF
        have = committed.read_bytes().decode("utf-8").replace("\r\n", "\n") if committed.is_file() else None
        if have != render_table(model):
            failures.append(f"{args.check_table}: differs from a fresh table: {TABLE_COMMAND}")

    per_rule = {rule: sum(1 for f in debts if f.rule == rule) for rule in BASELINED}
    on_disk = sum((root / s.folder).is_dir() for s in model.sets)
    s4 = {b.name: sum(len(joints(model, i).get(b.name, [])) for i in model.items if installed_into(model, i, b))
          for b in model.builds}
    print(f"check_sets: {len(model.sets)} sets ({on_disk} on disk), {len(model.builds)} build(s), "
          f"{sum(i.kind == 'adapter' for i in model.items)} adapters, "
          f"{sum(i.kind == 'declaration' for i in model.items)} declarations; baseline "
          + ", ".join(f"{r} {n}" for r, n in per_rule.items())
          + "; stock joints " + (", ".join(f"{b} {n}" for b, n in s4.items()) or "none")
          + (f"; {len(model.libraries)} librar{'y' if len(model.libraries) == 1 else 'ies'}" if model.libraries else ""))
    for line in failures:
        print(line)
    if failures:
        print(f"check_sets: {len(failures)} problem(s)")
        return 1
    print("check_sets: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
