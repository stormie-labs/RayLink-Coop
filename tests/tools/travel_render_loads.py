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


def render_row(payload: str) -> dict:
    fields: dict[str, str] = {}
    for pair in payload.split():
        name, sep, value = pair.partition("=")
        if not name or not sep or not value or name in fields:
            raise ValueError(f"invalid DX12 load field {name!r}")
        fields[name] = value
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
    return dict(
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


def render_loads(lines: Iterable[str]) -> list[dict]:
    rows = []
    for number, line in enumerate(lines, 1):
        _, marker, payload = line.partition("[DX12-load]")
        if not marker:
            continue
        try:
            rows.append(dict(line=number, **render_row(payload)))
        except (KeyError, ValueError) as error:
            raise ValueError(f"line {number}: {error}") from error
    if not rows:
        raise ValueError("no DX12 load records")
    return rows
