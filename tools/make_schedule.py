"""Schedule the units in a plan.json and write the runner's JSON and plan tables.

Each unit supplies id, stream, executor, hours, title and repository-relative files.
Use after for prerequisites and file_order for explicit chains of shared owners.
Optional pinned_waves lists the Opus IDs in each wave, starting at W0.
Use ownership_files when the brief's files include notes or placeholders.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations, pairwise
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CAP = {"opus": 5, "sol": 15}


@dataclass(frozen=True)
class Unit:
    id: str
    stream: str
    executor: str
    hours: int
    title: str
    files: list[str]
    ownership_files: frozenset[str]
    after: list[str]
    brief_ref: str
    schedule_title: str
    status: str
    note: str
    urgent: bool


def read_units(plan: dict) -> dict[str, Unit]:
    units = {}
    for row in plan["units"]:
        unit_id = row["id"]
        if unit_id in units:
            raise ValueError(f"duplicate unit ID {unit_id}")
        if row["executor"] not in CAP:
            raise ValueError(f"{unit_id} has unknown executor {row['executor']}")
        if type(row["hours"]) is not int or row["hours"] <= 0:
            raise ValueError(f"{unit_id} must have positive integer hours")
        units[unit_id] = Unit(
            unit_id, row["stream"], row["executor"], row["hours"], row["title"], row["files"],
            frozenset(row.get("ownership_files", row["files"])), row.get("after", []), row.get("brief_ref", ""),
            row.get("schedule_title", row["title"]), row.get("status", ""), row.get("note", ""),
            row.get("severity") == 1,
        )
    if not units:
        raise ValueError("plan contains no units")
    return units


def dependencies(units: dict[str, Unit], chains: dict[str, list[str]]) -> dict[str, set[str]]:
    after = {unit_id: set(unit.after) for unit_id, unit in units.items()}
    for file, chain in sorted(chains.items()):
        for unit_id in chain:
            if unit_id not in units:
                raise ValueError(f"chain {file} names unknown unit {unit_id}")
        for first, later in pairwise(chain):
            after[later].add(first)
    for unit_id, prereqs in after.items():
        for prereq in sorted(prereqs - units.keys()):
            raise ValueError(f"{unit_id} depends on unknown {prereq}")
    return after


def transitive_dependencies(after: dict[str, set[str]]) -> dict[str, set[str]]:
    ancestors = {}

    def visit(unit_id: str, stack: tuple[str, ...] = ()) -> set[str]:
        if unit_id in stack:
            raise ValueError(f"cycle at {unit_id}: {' -> '.join((*stack, unit_id))}")
        if unit_id not in ancestors:
            found = set(after[unit_id])
            for prereq in sorted(after[unit_id]):
                found.update(visit(prereq, (*stack, unit_id)))
            ancestors[unit_id] = found
        return ancestors[unit_id]

    for unit_id in after:
        visit(unit_id)
    return ancestors


def shared_owners(units: dict[str, Unit], ancestors: dict[str, set[str]]) -> dict[str, list[str]]:
    owners = defaultdict(list)
    for unit_id, unit in units.items():
        for file in unit.ownership_files:
            owners[file].append(unit_id)
    shared = {file: sorted(ids) for file, ids in sorted(owners.items()) if len(ids) > 1}
    unordered = [f"UNORDERED {file}: {first}, {later}" for file, ids in shared.items()
                 for first, later in combinations(ids, 2) if first not in ancestors[later] and later not in ancestors[first]]
    if unordered:
        raise ValueError("\n".join(unordered))
    return shared


def pinned_waves(units: dict[str, Unit], rows: list[list[str]] | None) -> dict[str, int]:
    if rows is None:
        return {}
    pins = {}
    for wave, ids in enumerate(rows):
        if len(ids) > CAP["opus"]:
            raise ValueError(f"W{wave} pins {len(ids)} opus units; limit {CAP['opus']}")
        for unit_id in ids:
            if unit_id not in units or units[unit_id].executor != "opus":
                raise ValueError(f"W{wave} pins {unit_id}, which is not an Opus unit")
            if unit_id in pins:
                raise ValueError(f"Opus unit {unit_id} is pinned more than once")
            pins[unit_id] = wave
    unpinned = sorted(unit.id for unit in units.values() if unit.executor == "opus" and unit.id not in pins)
    if unpinned:
        raise ValueError(f"missing pins for Opus units: {', '.join(unpinned)}")
    return pins


def schedule(units: dict[str, Unit], after: dict[str, set[str]], ancestors: dict[str, set[str]],
             pins: dict[str, int]) -> tuple[list[list[str]], dict[str, int]]:
    successors = defaultdict(list)
    for unit_id, prereqs in after.items():
        for prereq in prereqs:
            successors[prereq].append(unit_id)
    # Finish prerequisites before the earliest pinned successor and prioritize the longest weighted chain.
    horizon = len(units) + max(pins.values(), default=0) + 1
    deadline, critical = {}, {}
    for unit_id in reversed(ancestors):
        unit = units[unit_id]
        children = successors[unit_id]
        deadline[unit_id] = min([pins.get(unit_id, horizon), *(deadline[child] - 1 for child in children)])
        critical[unit_id] = unit.hours * (4 if unit.urgent else 1) + max((critical[child] for child in children), default=0)

    def priority(unit_id: str) -> tuple[int, bool, int, str]:
        return deadline[unit_id], not units[unit_id].urgent, -critical[unit_id], unit_id

    waves, wave_of = [], {}
    remaining = set(units)
    while remaining:
        wave = len(waves)
        ready = {unit_id for unit_id in remaining if after[unit_id] <= wave_of.keys()}
        pinned = sorted(unit_id for unit_id in remaining if pins.get(unit_id) == wave)
        for unit_id in pinned:
            if unit_id not in ready:
                missing = sorted(after[unit_id] - wave_of.keys())
                raise ValueError(f"W{wave} pins {unit_id} before prerequisites: {', '.join(missing)}")

        chosen, used, held = [], Counter(), set()
        for unit_id in pinned + sorted(ready - pins.keys(), key=priority):
            unit = units[unit_id]
            if used[unit.executor] >= CAP[unit.executor] or unit.ownership_files & held:
                if unit_id in pins:
                    raise ValueError(f"W{wave} cannot place pinned unit {unit_id}")
                continue
            chosen.append(unit_id)
            used[unit.executor] += 1
            held.update(unit.ownership_files)
        if not chosen:
            raise ValueError(f"stuck at W{wave}: {', '.join(sorted(remaining)[:10])}")
        waves.append(chosen)
        remaining.difference_update(chosen)
        wave_of.update((unit_id, wave) for unit_id in chosen)
    return waves, wave_of


def runner_schedule(waves: list[list[Unit]], after: dict[str, set[str]], plan: dict) -> list[dict]:
    result = []
    metadata = plan.get("wave_metadata", {})
    shared_gate = plan.get("shared_gate", "")
    for index, wave in enumerate(waves):
        entries = []
        for unit in wave:
            entry = dict(id=unit.id, stream=unit.stream, executor=unit.executor, files=unit.files,
                         brief_ref=unit.brief_ref, hours=unit.hours, after=sorted(after[unit.id]), title=unit.schedule_title)
            if unit.status:
                entry["status"] = unit.status
            if unit.note:
                entry["note"] = unit.note
            entries.append(entry)
        name = f"W{index}"
        meta = metadata.get(name, {})
        gate = " ".join(part for part in (meta.get("gate", ""), shared_gate) if part)
        result.append(dict(wave=name, start_after=[f"W{index - 1}"] if index else [], units=entries,
                           gate=gate, lead=meta.get("lead", [])))
    if end := plan.get("end_wave"):
        result.append(dict(wave=end["wave"], start_after=[result[-1]["wave"]], units=[],
                           gate=end.get("gate", ""), lead=end.get("lead", [])))
    return result


def markdown(waves: list[list[Unit]], metadata: dict, conflicts: dict[str, list[str]],
             after: dict[str, set[str]]) -> tuple[str, str, str]:
    fragment, wave_table, totals = [], [], Counter()
    conflict_table = ["| Файл | Порядок владельцев (волна) |\n", "|---|---|\n"]
    for index, wave in enumerate(waves):
        count = Counter(unit.executor for unit in wave)
        hours = sum(unit.hours for unit in wave)
        longest = max(unit.hours for unit in wave)
        streams = Counter(unit.stream for unit in wave)
        header = f"W{index} — Opus {count['opus']}, Sol {count['sol']}"
        fragment.append(f"## {header}, {hours} ч, самый длинный юнит {longest} ч, потоки {dict(streams)}\n\n")
        wave_table.append(f"### {header}; {hours} ч исполнителей, самый длинный юнит {longest} ч\n\n")
        wave_table.append("Потоки: " + ", ".join(f"{stream} {count}" for stream, count in sorted(streams.items())) + ".\n\n")
        wave_table.append("| Юнит | Поток | Исп. | Ч | Что |\n|---|---|---|---|---|\n")
        for unit in wave:
            prereqs = sorted(after[unit.id])
            suffix = " …" if len(prereqs) > 8 else ""
            fragment.append(f"- {unit.id} [{unit.stream} {unit.executor} {unit.hours}ч] {unit.title} | "
                            f"after: {', '.join(prereqs[:8])}{suffix}\n")
            title = unit.schedule_title.replace("|", "/")
            if unit.status == "running":
                title += " — **идёт**"
            if unit.note:
                title += " (" + unit.note.replace("|", "/") + ")"
            wave_table.append(f"| {unit.id} | {unit.stream} | {unit.executor} | {unit.hours} | {title} |\n")
            totals[unit.stream, unit.executor] += 1
            totals[unit.stream, "h"] += unit.hours
        fragment.append("\n")
        row = metadata.get(f"W{index}", {})
        if gate := row.get("gate"):
            wave_table.append(f"\n**Ворота W{index}.** {gate}\n\n")
        if lead := row.get("lead"):
            wave_table.append("Ведущая: " + "; ".join(lead) + ".\n\n")
        if not row:
            wave_table.append("\n")
    fragment.append("\n## shared files\n\n")
    wave_of = {unit.id: index for index, wave in enumerate(waves) for unit in wave}
    for file, owners in conflicts.items():
        order = sorted(owners, key=wave_of.__getitem__)
        fragment.append(f"{file} :: " + " -> ".join(f"{unit_id}(W{wave_of[unit_id]})" for unit_id in order) + "\n")
        label = file.removeprefix("engine/src/").removeprefix("gamedata/scripts/")
        conflict_table.append(f"| `{label}` | " + " → ".join(f"{unit_id} (W{wave_of[unit_id]})" for unit_id in order) + " |\n")
    fragment.append(f"\n## totals\n{sorted(totals.items())}\nunits {len(wave_of)}\n")
    return "".join(fragment), "".join(wave_table), "".join(conflict_table)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog="Relative paths start at the repository root.")
    parser.add_argument("--plan-dir", type=Path, required=True, help="directory containing plan.json")
    parser.add_argument("--output-json", type=Path, required=True, help="wave JSON consumed by run_units.ps1")
    parser.add_argument("--output-markdown", type=Path, required=True, help="summary of waves and shared files")
    parser.add_argument("--output-raw-json", type=Path, help="unit-to-wave index and dependency data")
    parser.add_argument("--output-waves-markdown", type=Path, help="wave and gate tables for the plan")
    parser.add_argument("--output-conflicts-markdown", type=Path, help="table of shared file owners")
    args = parser.parse_args()

    plan_path = (ROOT / args.plan_dir / "plan.json").resolve()
    targets = [args.output_json, args.output_markdown, args.output_raw_json,
               args.output_waves_markdown, args.output_conflicts_markdown]
    targets = [(ROOT / path).resolve() if path is not None else None for path in targets]
    paths = [path for path in targets if path is not None]
    try:
        if len(set(paths)) != len(paths) or plan_path in paths:
            raise ValueError("the plan and each output must have distinct paths")
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        units = read_units(plan)
        after = dependencies(units, plan.get("file_order", {}))
        ancestors = transitive_dependencies(after)
        conflicts = shared_owners(units, ancestors)
        pins = pinned_waves(units, plan.get("pinned_waves"))
        wave_ids, wave_of = schedule(units, after, ancestors, pins)
        waves = [sorted((units[unit_id] for unit_id in wave), key=lambda unit: (unit.stream, unit.id)) for wave in wave_ids]
        rows = runner_schedule(waves, after, plan)
        fragment, wave_table, conflict_table = markdown(waves, plan.get("wave_metadata", {}), conflicts, after)
        raw = {"units": {unit.id: dict(wave=wave_of[unit.id], stream=unit.stream, executor=unit.executor,
                                       hours=unit.hours, after=sorted(after[unit.id])) for unit in units.values()},
               "waves": wave_ids}
        contents = (json.dumps(rows, ensure_ascii=False, indent=1), fragment,
                    json.dumps(raw, ensure_ascii=False, indent=1), wave_table, conflict_table)
        for path, content in zip(targets, contents, strict=True):
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"make_schedule: {exc}", file=sys.stderr)
        return 1
    print(f"make_schedule: {len(units)} units in {len(waves)} waves")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
