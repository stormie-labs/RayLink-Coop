"""Raster primitives shared by the procedural Pillow atlases."""
from PIL import Image, ImageChops


def canvas(width: int, height: int | None, scale: int) -> Image.Image:
    height = width if height is None else height
    return Image.new("L", (width * scale, height * scale), 0)


def transparent_canvas(width: int, height: int) -> Image.Image:
    return Image.new("RGBA", (width, height), (0, 0, 0, 0))


def layer(big: Image.Image, mask: Image.Image, rgb: tuple[int, int, int], alpha: int = 255) -> Image.Image:
    lay = Image.new("RGBA", big.size, rgb + (0,))
    lay.putalpha(mask.point(lambda v: v * alpha // 255))
    return Image.alpha_composite(big, lay)


def downsample(big: Image.Image, scale: int) -> Image.Image:
    """Average premultiplied pixels before restoring straight RGB to avoid fringes."""
    r, g, b, a = big.split()
    pre = [ImageChops.multiply(c, a) for c in (r, g, b)] + [a]
    small = [c.reduce(scale) for c in pre]
    w, h = small[3].size
    out = transparent_canvas(w, h)
    px = out.load()
    R, G, B, A = (c.load() for c in small)
    for y in range(h):
        for x in range(w):
            al = A[x, y]
            if al:
                px[x, y] = tuple(min(255, int(round(c[x, y] * 255 / al))) for c in (R, G, B)) + (al,)
    return out
