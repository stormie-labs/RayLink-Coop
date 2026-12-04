"""Guard: the hygiene rules of docs/CODE_RULES.md that a machine can check (S1-S38, section 14; TOOL-9).

tools/check_layers.py holds the layer and mod-knowledge rules (L*); this script holds the rest: history in comments,
copies of registered helpers, hot-path shapes, file sizes, machine paths in tools and tests, the C++ form. It reads the
same tree model (check_layers.collect: engine/src without "3rd party", our Lua and the stock Lua) and the other files of
tools/, tests/ and the configs, and keeps today's violations in its own allow list, tools/static_allow.txt, with the
format and the ceiling rules of tools/layers/allow.py. The rules live in tools/static_rules/ (one module per family).

  python -I tools/check_static.py [--root DIR] [--write-allow [--reset-ceiling] [--introduce Sn ...]] [--rules S1,S7]
                                  [--warnings] [--fork-base REV]

tools/check_gates.py runs it on the model it built for check_layers (--layers, --checks), so G, T and release.py
verify see both checkers once per run.

Output: one line per violation `path:line: [Sn] code — why`, then warnings (stale rows; per warn rule the number of its
findings, every finding with --warnings), then `check_static: OK (N files, ceiling M, used K)` (exit 0) or
`check_static: FAIL (n)` (exit 1). Exit 2: an input file is missing or unreadable.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
from collections import defaultdict
from typing import Optional, Sequence

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import check_layers  # noqa: E402
from layers import allow  # noqa: E402
from static_rules import RULES, Hit, Tree, rule_number  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLOW_NAME = "static_allow.txt"
HEADER = (
    "Today's violations of the hygiene rules (tools/check_static.py, docs/CODE_RULES.md section 14).",
    "rule|path|code of the line, comments dropped, white space collapsed|count; `@name` rows count a quantity (a",
    "file's lines, a total over the tree). The ceiling only goes down: a cleanup lowers the rows and the ceiling in the",
    "same commit. Re-freeze from the repository root:",
    "python -B -I tools/check_static.py --root . --write-allow",
)


def kind_of(h: Hit) -> str:
    return h.kind or RULES[h.rule].kind


def scan_static(tree: Tree, only: Optional[set[str]] = None) -> list[Hit]:
    """Every hit of the registered rules (only: a subset of rule ids), in rule order."""
    hits: list[Hit] = []
    for rule_id in sorted(RULES, key=rule_number):
        if only is not None and rule_id not in only:
            continue
        for scan in RULES[rule_id].scans:
            for h in scan(tree):
                if h.rule != rule_id:
                    raise ValueError(f"a scan of {rule_id} yielded a hit of {h.rule}: {h}")
                hits.append(h)
    return hits


def describe(h: Hit) -> str:
    note = f" ({h.note})" if h.note else ""
    code = h.code if not h.code.startswith("@") else f"{h.code} {h.weight}"
    return f"{h.path}:{h.line}: [{h.rule}] {code}{note} — {RULES[h.rule].why}"


def main(argv: Optional[Sequence[str]] = None, model: Optional[check_layers.Model] = None) -> int:
    """model: the one tools/check_gates.py built for check_layers from the same tree (one model per run)."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--root", default=str(ROOT), help="repository root (default: this repository)")
    ap.add_argument("--layers", help="layers.txt (default <root>/tools/layers.txt)")
    ap.add_argument("--allow", help=f"{ALLOW_NAME} (default <root>/tools/{ALLOW_NAME})")
    ap.add_argument("--write-allow", action="store_true", help="rewrite the allow list from the tree, ceiling = its sum")
    ap.add_argument("--reset-ceiling", action="store_true",
                    help="with --write-allow: accept new rows and let the ceiling go up (the lead, after review)")
    ap.add_argument("--introduce", action="append", default=[], metavar="Sn",
                    help="with --write-allow --reset-ceiling: freeze today's rows of this refuse-new rule as it lands")
    ap.add_argument("--rules", help="only these rule ids, comma-separated (a partial run never writes the list)")
    ap.add_argument("--warnings", action="store_true", help="print every finding of the warn rules")
    ap.add_argument("--fork-base", help="the engine commit our stock additions are measured from (default: "
                    "tools/fork_base.txt)")
    args = ap.parse_args(argv)

    root = pathlib.Path(args.root).resolve()
    allow_path = pathlib.Path(args.allow) if args.allow else root / "tools" / ALLOW_NAME
    only = {r.strip() for r in args.rules.split(",") if r.strip()} if args.rules else None
    unknown = sorted((only or set()) - set(RULES))
    if unknown:
        print(f"check_static: unknown rule id(s): {', '.join(unknown)}")
        return 2
    if only is not None and args.write_allow:
        print("check_static: --write-allow needs every rule (drop --rules)")
        return 2
    try:
        layers_path = pathlib.Path(args.layers) if args.layers else root / "tools" / "layers.txt"
        if not layers_path.is_file():
            raise check_layers.InputError(f"missing input file layers.txt: {layers_path}")
        layers = model.layers if model is not None else check_layers.parse_layers(
            layers_path.read_text(encoding="utf-8"), root)
        if not args.write_allow and not allow_path.is_file():
            raise check_layers.InputError(f"missing input file {ALLOW_NAME}: {allow_path}")
        ceiling, allowed = (allow.parse(allow_path.read_text(encoding="utf-8"), ALLOW_NAME)
                            if allow_path.is_file() else (None, {}))
        if not args.write_allow and ceiling is None:
            raise check_layers.InputError(f"{ALLOW_NAME} has no '# ceiling: N' line: {allow_path}")
    except (OSError, UnicodeError, check_layers.InputError, allow.AllowError) as error:
        print(f"check_static: {error}")
        return 2

    sources = model.sources if model is not None else check_layers.collect(root, layers)
    tree = Tree(root, layers, sources, args.fork_base)
    try:
        hits = scan_static(tree, only)
    except check_layers.InputError as error:
        print(f"check_static: {error}")
        return 2

    refused = [h for h in hits if kind_of(h) == "refuse"]
    counted: dict[allow.Key, list[Hit]] = defaultdict(list)
    for h in hits:
        if kind_of(h) != "refuse":
            counted[(h.rule, h.path, h.code)].append(h)
    found = {k: sum(h.weight for h in items) for k, items in counted.items()}

    if args.write_allow:
        frozen_keys = {k for k, items in counted.items() if any(kind_of(h) == "frozen" for h in items)}

        def frozen(key: allow.Key) -> bool:
            return key in frozen_keys or (key[0] in RULES and RULES[key[0]].kind == "frozen")
        refusals = allow.write_refusals(found, allowed, ceiling, args.reset_ceiling, frozen, args.introduce)
        if refused:
            refusals.append(f"refusing --write-allow: {len(refused)} hit(s) of refuse rules (no allow row exists for "
                            "them): fix the lines first")
            refusals[:0] = [describe(h) for h in refused]
        if refusals:
            for line in refusals:
                print(line)
            print("check_static: --write-allow refused")
            return 1
        allow_path.write_text(allow.render(found, HEADER), encoding="utf-8", newline="\n")
        print(f"check_static: wrote {allow_path} ({len(found)} entries, ceiling {sum(found.values())})")
        return 0

    if only is not None:  # a partial run judges only its rules' rows
        allowed = {k: n for k, n in allowed.items() if k[0] in only}
    verdict = allow.compare(found, allowed, ceiling if only is None else None)
    failures: list[tuple[str, int, str]] = []
    for h in refused:
        failures.append((h.path, h.line, describe(h)))
    for key in verdict.over:
        items = counted[key]
        extra = f"  [{found[key]} found, {allowed.get(key, 0)} allowed]" if allowed.get(key, 0) else ""
        for h in items:
            failures.append((h.path, h.line, describe(h) + extra))
    for key, n in sorted(allowed.items()):
        if key[0] not in RULES:
            failures.append((f"tools/{ALLOW_NAME}", 0, f"tools/{ALLOW_NAME}: row of an unknown rule: {'|'.join(key)}|{n}"))
        elif RULES[key[0]].kind == "refuse":
            failures.append((f"tools/{ALLOW_NAME}", 0, f"tools/{ALLOW_NAME}: {key[0]} refuses every hit, it has no "
                             f"rows: {'|'.join(key)}|{n}"))
    if verdict.above_ceiling is not None:
        failures.append((f"tools/{ALLOW_NAME}", 1, f"tools/{ALLOW_NAME}:1: [ceiling] the rows add up to "
                         f"{verdict.above_ceiling}, above its ceiling {ceiling}: the ceiling only goes down"))
    failures.sort()

    for key, allow_n, have in verdict.stale:
        print(f"warning: stale allow entry (allowed {allow_n}, found {have}): {'|'.join(key)}")
    per_warn: dict[str, list[Hit]] = defaultdict(list)
    for h in hits:
        if kind_of(h) == "warn":
            per_warn[h.rule].append(h)
    for rule_id in sorted(per_warn, key=rule_number):
        items = per_warn[rule_id]
        print(f"warning: [{rule_id}] {len(items)} finding(s) — {RULES[rule_id].why}")
        if args.warnings:
            for h in items:
                print(f"warning: {describe(h)}")
    for _, _, text in failures:
        print(text)
    if failures:
        print(f"check_static: FAIL ({len(failures)})")
        return 1
    files = len(sources)
    print(f"check_static: OK ({files} files, ceiling {ceiling if only is None else '-'}, used {verdict.used})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
