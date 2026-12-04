"""The allow list of today's violations (TOOL-9), one format for tools/check_layers.py and tools/check_static.py.

A row is `rule|path|code of the line, comments dropped, white space collapsed|count`. The first `# ceiling: N` line holds
the sum of the counts; it only goes down. No line numbers: an edit elsewhere in a file does not break a row. A key
found more often than allowed fails on every line of it; found less often is a stale row (a warning: lower the list
with --write-allow). --write-allow rewrites the list from the tree and may only shrink it: a new or grown row, or a
higher ceiling, needs --reset-ceiling too (the lead, who reads the new rows first). A rule of kind `frozen` admits no
new row even then, unless the run names it with --introduce (the run that lands the rule and freezes today's debt).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Optional, Sequence

Key = tuple[str, str, str]  # (rule, path, normalised code of the line)

CEILING = re.compile(r"#\s*ceiling:\s*(\d+)\s*$")


class AllowError(Exception):
    pass


def parse(text: str, name: str) -> tuple[Optional[int], dict[Key, int]]:
    """(ceiling, rows) of an allow list; name is the file name for the error text."""
    ceiling: Optional[int] = None
    allowed: dict[Key, int] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = CEILING.match(line)
            if m and ceiling is None:
                ceiling = int(m.group(1))
            continue
        try:
            rule, rest = line.split("|", 1)
            path, rest = rest.split("|", 1)
            code, count = rest.rsplit("|", 1)
            key = (rule.strip(), path.strip(), code.strip())
            allowed[key] = allowed.get(key, 0) + int(count)
        except ValueError:
            raise AllowError(f"{name} line {number}: expected rule|path|code|count, got {raw!r}") from None
    return ceiling, allowed


def render(found: Mapping[Key, int], header: Sequence[str]) -> str:
    """The list for found counts: `# ceiling: <sum>`, the header lines as comments, the rows sorted (one tree, one
    file)."""
    rows = sorted(f"{rule}|{path}|{code}|{count}" for (rule, path, code), count in found.items() if count > 0)
    total = sum(count for count in found.values() if count > 0)
    return f"# ceiling: {total}\n" + "".join(f"# {h}\n" if h else "#\n" for h in header) + "".join(r + "\n" for r in rows)


@dataclass
class Verdict:
    over: list[Key] = field(default_factory=list)                    # found more often than allowed
    stale: list[tuple[Key, int, int]] = field(default_factory=list)  # (key, allowed, found): found less often
    used: int = 0                                                    # found lines the list covers
    above_ceiling: Optional[int] = None                              # the rows' sum, when above the ceiling


def compare(found: Mapping[Key, int], allowed: Mapping[Key, int], ceiling: Optional[int]) -> Verdict:
    verdict = Verdict()
    for key, count in sorted(found.items()):
        allow = allowed.get(key, 0)
        verdict.used += min(count, allow)
        if count > allow:
            verdict.over.append(key)
    for key, allow in sorted(allowed.items()):
        have = found.get(key, 0)
        if have < allow:
            verdict.stale.append((key, allow, have))
    total = sum(allowed.values())
    if ceiling is not None and total > ceiling:
        verdict.above_ceiling = total
    return verdict


def write_refusals(found: Mapping[Key, int], allowed: Mapping[Key, int], ceiling: Optional[int], reset: bool,
                   frozen: Callable[[Key], bool] = lambda key: False, introduce: Iterable[str] = ()) -> list[str]:
    """Why --write-allow may not write the list for found (empty: it may). frozen tells a row of a refuse-new rule
    (or a refuse-new hit of a mixed rule). A list that does not exist yet (ceiling None and no rows) is the first
    freeze: every row may enter."""
    first = ceiling is None and not allowed
    grown = sorted(k for k, n in found.items() if n > allowed.get(k, 0))
    lines: list[str] = []
    if first:
        return lines
    named = set(introduce)
    if reset:
        # a frozen line that moves to another file (a split of a big file) keeps its row as long as the rule's count of
        # that code over the whole tree does not grow
        found_code: dict[tuple[str, str], int] = {}
        allowed_code: dict[tuple[str, str], int] = {}
        for (rule, _, code), n in found.items():
            found_code[(rule, code)] = found_code.get((rule, code), 0) + n
        for (rule, _, code), n in allowed.items():
            allowed_code[(rule, code)] = allowed_code.get((rule, code), 0) + n
        locked = [k for k in grown if frozen(k) and k[0] not in named
                  and found_code[(k[0], k[2])] > allowed_code.get((k[0], k[2]), 0)]
        for k in locked:
            lines.append(f"new or grown in a refuse-new rule: {'|'.join(k)} ({found[k]} found, {allowed.get(k, 0)} "
                         f"allowed): fix the line; only the run that lands {k[0]} freezes its debt (--introduce {k[0]})")
        return lines
    for k in grown:
        lines.append(f"new or grown: {'|'.join(k)} ({found[k]} found, {allowed.get(k, 0)} allowed)")
    total = sum(n for n in found.values() if n > 0)
    if grown:
        lines.append(f"refusing --write-allow: {len(grown)} entr{'y' if len(grown) == 1 else 'ies'} new or grown. "
                     "--write-allow only lowers the list (a dropped line is not traded for a new one): fix the new "
                     "lines, or (the lead, after review) add --reset-ceiling")
    elif ceiling is not None and total > ceiling:
        lines.append(f"refusing --write-allow: {total} violation(s) > ceiling {ceiling}. Fix the new ones, or (the "
                     "lead, after review) add --reset-ceiling")
    return lines
