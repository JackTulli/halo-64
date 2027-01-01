"""More dithering for the low-colour textures (the texture picker's option):
the 16 colours of a CI4 texture and the 16 (I4) or 8 (IA4) greys. Without it
a texel takes the nearest step, and a smooth gradient between two steps comes
out as bands; with it each texel's rounding error is spread to the texels
right of and below it (Floyd-Steinberg: 7, 3, 5 and 1 sixteenths), so the
shades between the steps come back as a fine pattern, which the RDP's
filtering softens. The palettes are the converter's own (level.py
split_palette, cutout_palette; a median cut for a plain texture): only which
entry each texel takes changes.
"""

from PIL import Image

from .kept import kept

# (dx, dy, sixteenths)
SPREAD = ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1))


def dither_values(values, width, steps):
    """values (0..1, row by row) to multiples of 1/steps, the error spread"""
    work = list(values)
    height = len(work) // width
    out = [0.0] * len(work)
    for y in range(height):
        for x in range(width):
            i = y * width + x
            value = work[i]
            q = max(0, min(steps, round(value * steps))) / steps
            out[i] = q
            error = value - q
            for dx, dy, w in SPREAD:
                xx, yy = x + dx, y + dy
                if 0 <= xx < width and yy < height:
                    work[yy * width + xx] += error * w / 16
    return out


def grey_steps(grey, top, steps, dither=False, base=0):
    """a grey image (L) stretched from base, no more than its darkest texel, to
    its brightest one (top) and put on steps + 1 levels (15: I4, 7: IA4), as
    level.py grey_texture and stretch_greys do; with dither the error spread"""
    span = top - base
    if not dither:
        return grey.point(lambda v: int(round(round(max(0, v - base) / span * steps) * 255 / steps)))
    values = dither_values([min(1.0, (v - base) / span) for v in grey.getdata()], grey.width, steps)
    out = Image.new("L", grey.size)
    out.putdata([int(round(v * 255)) for v in values])
    return out


def dither_indices(pixels, width, palette, candidates):
    """each texel's palette entry, the error spread: pixels (r, g, b) row by
    row; palette [(r, g, b)]; candidates(i) the entries texel i may take, or
    an int: the entry it takes whatever its colour (a cut-out's), its error
    spread to no one"""
    work = [list(p) for p in pixels]
    height = len(work) // width
    fixed = {}
    out = [0] * len(work)
    for y in range(height):
        for x in range(width):
            i = y * width + x
            allowed = candidates(i)
            if isinstance(allowed, int):
                out[i] = allowed
                fixed[i] = True
                continue
            p = work[i]
            best = min(allowed, key=lambda e: sum((palette[e][k] - p[k]) ** 2 for k in range(3)))
            out[i] = best
            error = [p[k] - palette[best][k] for k in range(3)]
            for dx, dy, w in SPREAD:
                xx, yy = x + dx, y + dy
                if 0 <= xx < width and yy < height:
                    j = yy * width + xx
                    for k in range(3):
                        work[j][k] += error[k] * w / 16
    return out


def _palette(image):
    entries = image.getpalette()[:48]
    entries += [0] * (48 - len(entries))
    return [tuple(entries[i:i + 3]) for i in range(0, 48, 3)]


def colours(img, dither=False):
    """img (RGB) in 16 colours (median cut), as a paletted image"""
    rgb = img.convert("RGB")
    quantized = rgb.quantize(colors=16, method=Image.Quantize.MEDIANCUT,
                             dither=Image.Dither.NONE)
    # (16 entries always: an image of fewer colours had a shorter palette,
    # which mksprite kept -- a CI4 load reads 16)
    palette = _palette(quantized)
    used = sorted({index for _, index in quantized.getcolors(256)})
    quantized.putpalette([c for colour in palette for c in colour])
    if not dither:
        return quantized
    # (the entries the median cut made, not the padding)
    indices = dither_indices(list(rgb.getdata()), rgb.width, palette, lambda i: used)
    quantized.putdata(indices)
    return quantized


def split(img, mask, cutout=False, dither=False):
    """level.py split_palette (the player's colour: entries 8-15 inside the
    mask), the entries chosen with the error spread"""
    from .level import split_palette, CUTOUT_ALPHA
    made = split_palette(img, mask, cutout=cutout)
    out, transparency = made if cutout else (made, None)
    if not dither:
        return out, transparency
    palette = _palette(out)
    rgba = list(img.convert("RGBA").getdata())
    inside = [m >= 128 for m in mask.getdata()]

    def candidates(i):
        if cutout and rgba[i][3] < CUTOUT_ALPHA:
            return 7
        if inside[i]:
            return range(8, 16)
        return range(7) if cutout else range(8)
    out.putdata(dither_indices([p[:3] for p in rgba], img.width, palette, candidates))
    return out, transparency


def cutout(img, dither=False):
    """level.py cutout_palette (entry 15 transparent), the entries chosen with
    the error spread"""
    from .level import cutout_palette, CUTOUT_ALPHA
    out, transparency = cutout_palette(img)
    if not dither:
        return out, transparency
    palette = _palette(out)
    rgba = list(img.convert("RGBA").getdata())
    out.putdata(dither_indices([p[:3] for p in rgba], img.width, palette,
                               lambda i: 15 if rgba[i][3] < CUTOUT_ALPHA else range(15)))
    return out, transparency


def fitted_palette(counts, size):
    """at most `size` colours for {(r, g, b): texels}, the squared errors'
    sum small: the group of the largest error split in two until there are
    enough, all settled between (Lloyd). A median cut splits by the number of
    texels, and a small light lost its colour to the metal around it"""
    # (alike in the 5 bits the N64 keeps: one colour)
    alike = {}
    for (r, g, b), n in sorted(counts.items()):
        group = alike.setdefault((r >> 3, g >> 3, b >> 3), [0, 0, 0, 0])
        for k, v in enumerate((r * n, g * n, b * n, n)):
            group[k] += v
    colours = [(r / n, g / n, b / n, n) for r, g, b, n in alike.values()]

    def settle(means):
        """the colours by the nearest mean, and the groups' own means"""
        groups = [[] for _ in means]
        for c in colours:
            r, g, b, _ = c
            best = None
            for i, (x, y, z) in enumerate(means):
                d = (r - x) * (r - x) + (g - y) * (g - y) + (b - z) * (b - z)
                if best is None or d < best:
                    best, at = d, i
            groups[at].append(c)
        groups = [g for g in groups if g]
        return groups, [[sum(c[k] * c[3] for c in g) / sum(c[3] for c in g) for k in range(3)] for g in groups]

    groups, means = settle([(0.0, 0.0, 0.0)])
    while len(means) < size:
        worst = None
        for i, g in enumerate(groups):
            spread = [sum((c[k] - means[i][k]) ** 2 * c[3] for c in g) for k in range(3)]
            if worst is None or sum(spread) > worst[0]:
                worst = (sum(spread), i, spread.index(max(spread)))
        spread, i, k = worst
        if len(groups[i]) < 2 or spread <= 0.0:
            break
        halves = [[c for c in groups[i] if (c[k] > means[i][k]) == high] for high in (False, True)]
        means[i:i + 1] = [[sum(c[j] * c[3] for c in g) / sum(c[3] for c in g) for j in range(3)] for g in halves]
        groups, means = settle(means)
    for _ in range(4):
        groups, means = settle(means)
    return [tuple(int(v + 0.5) for v in m) for m in means]


def fitted(img, used, mask=None, transparent=None):
    """img in 16 colours fitted to its texels in use (a flag each): inside
    the mask (level.py split_palette) entries 8-15, outside 0-7; with
    `transparent` (the least opaque alpha) entry 15, or 7 of a split palette,
    is transparent. The paletted image and its PNG transparency (or None)"""
    img = img.convert("RGBA")
    palette, indices = kept("fitted", (img.size, img.tobytes(), list(map(bool, used)), mask and mask.tobytes(), transparent),
                            lambda: fitted_colours(img, used, mask, transparent))
    out = Image.new("P", img.size)
    out.putpalette([c for colour in palette for c in colour])
    out.putdata(indices)
    if transparent is None:
        return out, None
    each = 16 if mask is None else 8
    return out, bytes([255] * (each - 1) + [0] + [255] * (16 - each))


def fitted_colours(img, used, mask, transparent):
    """fitted's palette, and each texel's entry"""
    rgba = list(img.getdata())
    halves = [0] * len(rgba) if mask is None else [int(m >= 128) for m in mask.getdata()]
    cut = [transparent is not None and p[3] < transparent for p in rgba]
    each = 16 if mask is None else 8
    palette = []
    for half in range(16 // each):
        size = each - 1 if transparent is not None and half == 0 else each
        texels = [(p[:3], u) for p, h, c, u in zip(rgba, halves, cut, used) if h == half and not c]
        counts = {}
        for c, _ in [t for t in texels if t[1]] or texels or [((0, 0, 0), 0)]:
            counts[c] = counts.get(c, 0) + 1
        entries = fitted_palette(counts, size)
        entries += entries[-1:] * (size - len(entries))
        if size < each:
            total = sum(counts.values())
            entries.append(tuple(int(sum(c[k] * n for c, n in counts.items()) / total) for k in range(3)))
        palette += entries
    cache, indices = {}, []
    for p, half, c in zip(rgba, halves, cut):
        if c:
            indices.append(each - 1)
            continue
        key = (p[:3], half)
        if key not in cache:
            size = each - 1 if transparent is not None and half == 0 else each
            cache[key] = min(range(half * each, half * each + size),
                             key=lambda i: sum((palette[i][k] - p[k]) ** 2 for k in range(3)))
        indices.append(cache[key])
    return palette, indices
