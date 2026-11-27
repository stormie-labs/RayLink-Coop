"""Encode straight RGBA pixels as an uncompressed, single-level A8R8G8B8 DDS."""
import argparse
from pathlib import Path
import struct
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL.Image import Image


UINT32_MAX = (1 << 32) - 1


def encode_dds_argb(
    width: int, height: int, rgba: bytes | bytearray, *, clear_transparent_rgb: bool = False,
) -> bytes:
    if type(width) is not int or type(height) is not int or width <= 0 or not 0 < height <= UINT32_MAX:
        raise ValueError("DDS dimensions must be positive 32-bit integers")
    pitch = width * 4
    if pitch > UINT32_MAX:
        raise ValueError("DDS row pitch exceeds the 32-bit header field")
    expected = pitch * height
    if len(rgba) != expected:
        raise ValueError(f"expected {expected} RGBA bytes for {width}x{height}, got {len(rgba)}")

    header = struct.pack(
        "<4s7I44x8I5I",
        b"DDS ", 124, 0x100F, height, width, pitch, 0, 1,
        32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000,
        0x1000, 0, 0, 0, 0,
    )
    bgra = bytearray(rgba)
    bgra[0::4], bgra[2::4] = rgba[2::4], rgba[0::4]
    if clear_transparent_rgb:
        for offset in range(0, len(bgra), 4):
            if bgra[offset + 3] == 0:
                bgra[offset:offset + 3] = b"\0\0\0"
    return header + bgra


def write_dds_argb(img: "Image", path: Path) -> None:
    data = encode_dds_argb(*img.size, img.convert("RGBA").tobytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("width", type=int)
    parser.add_argument("height", type=int)
    parser.add_argument("--clear-transparent-rgb", action="store_true",
                        help="zero RGB wherever alpha is zero")
    args = parser.parse_args()
    try:
        data = encode_dds_argb(args.width, args.height, sys.stdin.buffer.read(),
                               clear_transparent_rgb=args.clear_transparent_rgb)
    except ValueError as exc:
        parser.error(str(exc))
    sys.stdout.buffer.write(data)


if __name__ == "__main__":
    main()
