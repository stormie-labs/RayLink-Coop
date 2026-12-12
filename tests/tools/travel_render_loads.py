"""Read completed LevelLoadTimings reports independently of transition clocks."""
import re
from typing import Iterable


PHASES = ("shaders", "geometry", "visuals", "details", "sectors_to_lights")


def counter(text: str, bits: int) -> int:
    if not re.fullmatch(r"[0-9]+", text) or int(text) >= 1 << bits:
        raise ValueError(f"invalid unsigned {bits}-bit counter {text!r}")
    return int(text)


def micros(text: str) -> int:
    # The producer prints milliseconds to three decimals. Keep arithmetic
    # integral through the residual and consistency checks.
    if not re.fullmatch(r"[0-9]+\.[0-9]{3}", text):
        raise ValueError(f"invalid millisecond duration {text!r}")
    return counter(text.replace(".", ""), 64)


def percent(part: int, total: int) -> float | None:
    return 100 * part / total if total else None


def parse_fields(payload: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for pair in payload.split():
        name, sep, value = pair.partition("=")
        if not name or not sep or not value or name in fields:
            raise ValueError(f"invalid DX12 load field {name!r}")
        fields[name] = value
    return fields


def report_id(fields: dict[str, str]) -> int:
    value = counter(fields["load_id"], 64)
    if not value:
        raise ValueError("load_id must be positive")
    return value


def render_row(fields: dict[str, str]) -> dict:
    total = micros(fields["render_ms"])
    stages = {name: micros(fields[name + "_ms"]) for name in PHASES}
    # The first interval ends at the shader phase start. The second runs
    # from after EndShaders bookkeeping to the geometry phase start.
    if "before_shaders_ms" in fields or "shaders_to_geometry_ms" in fields:
        stages["before_shaders"] = micros(fields["before_shaders_ms"])
        gap = fields["shaders_to_geometry_ms"]
        if gap == "-1.000":
            if any(stages[name] for name in ("geometry", "visuals", "details")):
                raise ValueError("skipped geometry conflicts with client phases")
        else:
            stages["shaders_to_geometry"] = micros(gap)
    # Rounding to the same precision preserves the order of nested durations.
    for name, duration_us in stages.items():
        if duration_us > total:
            raise ValueError(f"{name}_ms exceeds render_ms")
    outside = total - sum(stages.values())
    # Each positive phase can round up by half a microsecond and the total
    # can round down by another half. A printed zero cannot round upwards.
    if -2 * outside > 1 + sum(value > 0 for value in stages.values()):
        raise ValueError("renderer phases exceed the load duration")
    shaders = stages["shaders"]
    calls = counter(fields["shader_thread_crc_calls"], 64)
    crc = micros(fields["shader_thread_crc_ms"])
    if crc > shaders or (crc and not calls):
        raise ValueError("inconsistent shader-thread CRC duration")
    row: dict = dict(
        render_ms=total / 1000, shader_slots=counter(fields["shader_slots"], 32),
        phases=[dict(phase=name, ms=value / 1000, render_pct=percent(value, total))
                for name, value in sorted(stages.items(), key=lambda item: -item[1])],
        outside_phases_ms=max(0, outside) / 1000, rounding_overlap_ms=max(0, -outside) / 1000,
        crc_fast=counter(fields["crc_fast"], 1), shader_thread_crc_calls=calls,
        shader_thread_crc_ms=crc / 1000, crc_pct_of_shaders=percent(crc, shaders),
        shaders_minus_recorded_crc_ms=(shaders - crc) / 1000,
        scope="One renderer load in wall time. No attempt ID or GPU readiness is recorded. "
              "Zero geometry, visuals and details can mean the server skipped them. "
              "The residual includes work between phases and rounding. Shader-thread CRC includes nested reads "
              "and truncates each call to microseconds. The rest of shader time can include waits and cache hits.",
    )

    if "load_id" in fields:
        row["shader_profile"] = dict(
            load_id=report_id(fields), missing=list(DETAILS),
            scope="Inclusive shader-thread measurements within this renderer load. "
                  "Times overlap and must not be added to each other or to the load phases. "
                  "Missing groups are unknown. IDs apply only within a single process log.")
    return row


# Only the producer's process-local ID links the renderer and its detail lines. Older detail
# records have no reliable owner, even when printed next to a load.
DETAILS = {
    "load": ("early_bump early_reads bump_waits bump_wait_ms texture_requests texture_ms vs_ps_hits "
             "vs_ps_misses variants variants_ms vs_ps_lookup_ms material_calls material_ms slowest_slot slowest_ms"),
    "stages": ("inclusive cache_hits cache_files cache_read_ms compile_calls compile_ms create_calls "
               "create_ms reflect_calls reflect_ms"),
    "cache": ("generated_hits package_hits absent truncated source_crc_miss bytecode_crc_miss "
              "cached_create_failed compile_failed compiled_create_failed validate_calls validate_ms"),
}
MARKER = re.compile(r"\[DX12-(load|shader-(load|stages|cache)|(material-pairs))\]")


def attach_detail(row: dict, group: str, fields: dict[str, str], number: int) -> None:
    profile = row["shader_profile"]
    if group in profile:
        raise ValueError(f"duplicate shader {group} for load_id={profile['load_id']}")
    detail: dict[str, int | float | None] = {"line": number}
    for key in DETAILS[group].split():
        value = fields[key]
        if key.endswith("_ms"):
            detail[key] = micros(value) / 1000
        elif key == "slowest_slot" and value == "-1":
            detail[key] = None
        else:
            detail[key] = counter(value, 1 if key in ("early_bump", "inclusive") else 32)
    if group == "load":
        calls = counter(fields["material_calls"], 32)
        slot = detail["slowest_slot"]
        if (calls > row["shader_slots"] or bool(calls) != (slot is not None)
                or (slot is not None and slot >= row["shader_slots"])
                or micros(fields["slowest_ms"]) > micros(fields["material_ms"])
                or (not calls and micros(fields["material_ms"]))):
            raise ValueError("inconsistent material slots or durations")
    if group == "stages" and detail["inclusive"] != 1:
        raise ValueError("expected inclusive shader timings")
    profile[group] = detail
    profile["missing"].remove(group)
    if "cache" in profile and "stages" in profile:
        cache = profile["cache"]
        if cache["generated_hits"] + cache["package_hits"] != profile["stages"]["cache_hits"]:
            raise ValueError("inconsistent shader cache hits")


def attach_material_pairs(row: dict, fields: dict[str, str], number: int,
                          shader_us: int) -> tuple[int, int] | None:
    profile = row["shader_profile"]
    if "material_pairs" in profile:
        raise ValueError(f"duplicate material pairs for load_id={profile['load_id']}")
    if fields.keys() == {"load_id", "pairs_unavailable"}:
        if fields["pairs_unavailable"] != "allocation":
            raise ValueError("unknown reason material pairs are unavailable")
        profile["material_pairs"] = dict(line=number, pairs_unavailable="allocation")
        return None
    if fields.keys() != {"load_id", "unique_pairs", "repeated_pairs", "repeated_ms"}:
        raise ValueError("invalid material pair fields")
    unique = counter(fields["unique_pairs"], 32)
    repeated = counter(fields["repeated_pairs"], 32)
    elapsed = micros(fields["repeated_ms"])
    if (unique + repeated > row["shader_slots"] or (repeated and not unique)
            or (elapsed and not repeated) or elapsed > shader_us):
        raise ValueError("inconsistent material pair counts or duration")
    profile["material_pairs"] = dict(line=number, unique_pairs=unique, repeated_pairs=repeated,
                                     repeated_ms=elapsed / 1000)
    return unique + repeated, elapsed


def render_loads(lines: Iterable[str]) -> list[dict]:
    rows = []
    by_id: dict[int, tuple[dict, int]] = {}
    material_checks: dict[int, dict[str, tuple[int, int]]] = {}
    for number, line in enumerate(lines, 1):
        marker = MARKER.search(line)
        if not marker:
            continue
        group = marker.group(2)
        payload = line[marker.end():]
        if group and "load_id=" not in payload:
            continue
        pairs = marker.group(3)
        try:
            fields = parse_fields(payload)
            if group or pairs:
                load_id = report_id(fields)
                if load_id not in by_id:
                    raise ValueError(f"no preceding renderer load for load_id={load_id}")
                row, shader_us = by_id[load_id]
                measured = None
                if pairs:
                    measured = attach_material_pairs(row, fields, number, shader_us)
                elif group:
                    attach_detail(row, group, fields, number)
                    if group == "load":
                        measured = counter(fields["material_calls"], 32), micros(fields["material_ms"])
                if measured is not None:
                    checks = material_checks.setdefault(load_id, {})
                    checks["pairs" if pairs else "load"] = measured
                    if "pairs" in checks and "load" in checks:
                        (pair_count, repeated_us), (material_count, material_us) = checks["pairs"], checks["load"]
                        if pair_count != material_count or repeated_us > material_us:
                            raise ValueError("material pairs conflict with material calls or duration")
                        del material_checks[load_id]
                continue
            row = dict(line=number, **render_row(fields))
            rows.append(row)
            if "shader_profile" in row:
                load_id = row["shader_profile"]["load_id"]
                if load_id in by_id:
                    raise ValueError(f"duplicate load_id={load_id}, use one log per process")
                by_id[load_id] = row, micros(fields["shaders_ms"])
        except (KeyError, ValueError) as error:
            raise ValueError(f"line {number}: {error}") from error
    if not rows:
        raise ValueError("no DX12 load records")
    return rows
