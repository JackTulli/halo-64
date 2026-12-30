"""A level's permanent decals -- the team symbols outside Battle Creek's and
Blood Gulch's bases, Sidewinder's and Longest's stripes, Boarding Action's
numbers -- baked into its render geometry, drawn with the level.

Halo makes them when their cluster comes into view (structure_runtime_decals.c):
decal_new with the permanent bit, a ray from the BSP's runtime decal along
its yaw and pitch to the surface, the decal's rectangle laid on it
(decals.c decal_new_from_collision) and clipped against that surface and
its neighbours within the decal's wrap angle. They never age and are never
pushed out of the decal pool. The N64 made them as the weapons' marks are
made (n64_paint.c): in the same 32-mark ring, faded out after 30 seconds,
turned to a random angle, the stripes four times too tall, cut to the one
face hit -- and a few plasma hits overwrote them.

Here each one is laid as Halo lays it -- the same ray, axes, extent and
texture coordinates -- on the level's own render triangles, clipped to the
rectangle, and kept as triangles of a material of its own: its bitmap's ink
(IA8 + the ink's colour on the vertices, as decal_bank.py's marks), drawn
transparent and a nearer layer above the surface under it (level_panels.py's
MATERIAL_NEARER: a few depth steps nearer, so it never fights the wall for
depth). The renderer draws them with the level's other transparent batches:
no CPU work a frame, no mark of the ring. A transparent material with a
nearer layer is a baked decal (level_panels.py never draws a transparent
material nearer): the engine then makes no marks for the map's permanent
decals (structure_runtime_decals.c, n64_render_level_decals_baked).

Only the triangles' materials and the level's own data change: the map's
tags, its collision and its image are not read differently or written."""

import math
import struct

from PIL import Image

from .bitmaps import bitmap_images, decode
from .decal_bank import material_ink

# decal_definition flags (decal_definitions.h)
NO_RANDOM_ROTATION = 1 << 3
WATER_EFFECT = 1 << 4
SNAP_TO_AXIS = 1 << 5
PRESERVE_ASPECT = 1 << 8
# by decal type (scratch, splatter, burn, painted sign): the largest angle
# (degrees) between the decal's plane and a surface it is laid on, and the
# sphere (times its radius) whose surfaces it may spread to
# (decals.c decal_wrap_parameters)
WRAP_ANGLE = (40.0, 40.0, 40.0, 10.0)
EXCLUSION_RADIUS = 1.5
# the ray from a runtime decal to its surface is the decal's direction, a
# unit long (decal_new: collision_test_vector with the "velocity")
RAY_LENGTH = 1.0
# a decal's texture: IA8 (4 bits of ink brightness, 4 of coverage), this
# many texels a unit of the decal a side (a 1-unit symbol 64 x 64, a 1 x
# 0.25 stripe 64 x 16, Boarding Action's 0.25 x 1 numbers 16 x 64: a texel
# about 3 pixels wide a unit away -- decal_bank.py's marks have 32 x 32, and
# a symbol a player walks up to was blurred at that), at most DECAL_TEXELS
# (4 KB: all of TMEM, one cycle, no mipmaps). Each stays in memory with the
# level: 10 KB on Battle Creek, 8 KB on Blood Gulch
TEXELS_PER_UNIT = 64
DECAL_TEXELS = 4096
# the most decals of a chain (a decal's "next decal in chain") baked
CHAIN = 4
# Halo's framebuffer blend function "add" (rasterizer_xbox_decals.c and
# rasterizer_xbox.c: ONE, ONE -- the surface plus the texel x the decal's
# colour x its intensity, at most 255; the team symbols and the stripes).
# The N64 lays a decal's ink over the surface (alpha-over: the surface x
# (1 - coverage) + the ink x coverage), its coverage x ink that texel x
# colour (ink_texture: coverage = the texel's largest channel): the ink
# alone darkened the surface under it by the coverage, and the symbols read
# faint, most on a light wall. Such a decal is drawn as Halo's sum over the
# mean colour M of the surfaces it lies on (surface_colour): its coverage x
# a gain g, its colour ink / g + M -- over M the alpha-over gives M + ink x
# coverage, at most 255 -- g the least that keeps that colour within 1
# (ADD_GAIN at most). Its texture is the coverage alone (I4: the colour is
# the vertices'), one for each gain its decals need (ADD_GAINS a bitmap at
# most: two I4 take the room of the one IA8 they replace). (The RDP's
# additive blender gives the sum over any surface, but wraps past 255 to
# black where Halo caps it: Blood Gulch's light walls under the red symbol
# reach 286)
ADD_BLEND = 3
ADD_GAIN = 4.0
ADD_GAINS = 2


def add_gain(ink, under):
    """the least gain (1 to ADD_GAIN) that keeps ink / gain + under within
    1 in every channel (ADD_GAIN where a channel has no room left)"""
    gain = 1.0
    for c, u in zip(ink, under):
        # (a channel without ink needs no gain, whatever its room)
        if c <= 0.0:
            continue
        room = 1.0 - u
        gain = max(gain, ADD_GAIN if c >= room * ADD_GAIN else c / room)
    return min(ADD_GAIN, gain)


def coverage_texture(image, blend, size, gain):
    """an added decal's texture: its coverage (ink_texture's) x gain, at
    most 1, as sixteen levels of grey (I4: "L", levels times 17)"""
    ink, _ = ink_texture(image, blend, size, gain)
    out = Image.new("L", ink.size)
    out.putdata([a for _, a in ink.getdata()])
    return out
# a decal material's nearer layer at most (MATERIAL_NEARER_LAYERS' two
# bits: level_panels.py)
LAYERS = 3
# two render triangles share an edge when their ends agree to this (units)
WELD = 1.0 / 512
# a surface coplanar with the hit one (units off its plane): laid on even
# where the render mesh's split triangles do not share whole edges
COPLANAR = 1.0 / 64
EPSILON = 1e-6
# The level's positions are kept to 1/64 unit (level.py POSITION_SCALE): a
# corner moves up to sqrt(3)/128 when rounded, and so do the corners of the
# surface under it -- Battle Creek's red symbols came out up to 0.014 unit
# behind their walls, which the nearer layer's 2 depth steps do not make up
# close by (a step is about d^2/2048 units d units away: 0.002 at 2), and
# parts of a symbol failed the depth test up close. So a decal is lifted off
# its surfaces, all of it along one direction (its pieces' surfaces' mean
# normal: pieces that share an edge across a crease keep sharing it), by the
# least multiple of LIFT_STEP that leaves each of its corners, rounded, at
# least LIFT_CLEAR in front of its surface, rounded (lift_decal). At most
# LIFT_MOST. A surface the rounding tilts more than LIFT_TILT off its own
# plane (a sliver) is left out of the test: no lift clears it, and it covers
# next to no pixels
LIFT_STEP = 1.0 / 512
LIFT_CLEAR = 1.0 / 1024
LIFT_MOST = 1.0 / 16
LIFT_TILT = 0.5


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _normalized(a):
    length = math.sqrt(_dot(a, a))
    return _scale(a, 1.0 / length) if length > EPSILON else (0.0, 0.0, 0.0)


def projection_axis(n):
    """Halo's projection_from_vector3d: the axis a vector is most along (z
    first, then y, in a tie)"""
    i, j, k = (abs(c) for c in n)
    if k >= j and k >= i:
        return 2
    return 1 if j >= i else 0


def _axis_vector(v):
    """the signed world axis a vector is most along"""
    axis = projection_axis(v)
    out = [0.0, 0.0, 0.0]
    out[axis] = 1.0 if v[axis] > 0.0 else -1.0
    return tuple(out)


def decal_axes(normal, direction, flags):
    """the decal's (forward, left) on a surface of this normal, hit along
    direction: decal_new_from_collision's axes for a decal with no random
    rotation (cosine -1, sine 0), snapped to an axis if its flags say so.
    None for a decal Halo turns to a random angle (the converter takes
    none of those: every permanent decal on the stock maps has the flag)"""
    if not flags & NO_RANDOM_ROTATION or _dot(normal, direction) >= -EPSILON:
        return None
    if flags & SNAP_TO_AXIS:
        axis = _axis_vector(direction)
        # (the surface is hit from its front: the normal subtracted)
        axis = _normalized(_sub(axis, normal) if _dot(normal, direction) <= 0.0 else _add(axis, normal))
        tangent = _cross(normal, axis)
        bitangent = _cross(normal, tangent)
        if _dot(tangent, tangent) < EPSILON or _dot(bitangent, bitangent) < EPSILON:
            # (the direction along the normal: its reflection's axis)
            reflection = -_dot(direction, normal)
            axis = _axis_vector(_add(_scale(normal, reflection), direction))
            axis = _normalized(_add(axis, normal) if _dot(axis, normal) > 0.0 else _sub(axis, normal))
            tangent = _cross(normal, axis)
            bitangent = _cross(normal, tangent)
    else:
        tangent = _cross(normal, direction)
        bitangent = _cross(normal, tangent)
    tangent, bitangent = _normalized(tangent), _normalized(bitangent)
    if _dot(tangent, tangent) < 0.5 or _dot(bitangent, bitangent) < 0.5:
        return None
    # forward = cosine x bitangent - sine x tangent, left = cosine x tangent
    # + sine x bitangent, with cosine -1 and sine 0
    return _scale(bitangent, -1.0), _scale(tangent, -1.0)


def _project(p, axis):
    """a point on the plane across a world axis (project_point3d: the two
    other coordinates; which way round does not change a texture coordinate,
    a ratio of two cross products)"""
    return (p[(axis + 1) % 3], p[(axis + 2) % 3])


def _cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _clip(polygon, a, b):
    """the part of a convex 2D polygon left of the line a -> b (Sutherland
    and Hodgman), each point with its 3D place carried: (2D, 3D)"""
    out = []
    count = len(polygon)
    for i in range(count):
        p, q = polygon[i], polygon[(i + 1) % count]
        dp = _cross2((b[0] - a[0], b[1] - a[1]), (p[0][0] - a[0], p[0][1] - a[1]))
        dq = _cross2((b[0] - a[0], b[1] - a[1]), (q[0][0] - a[0], q[0][1] - a[1]))
        if dp >= 0.0:
            out.append(p)
        if (dp >= 0.0) != (dq >= 0.0):
            t = dp / (dp - dq)
            out.append(((p[0][0] + (q[0][0] - p[0][0]) * t, p[0][1] + (q[0][1] - p[0][1]) * t),
                        tuple(p[1][k] + (q[1][k] - p[1][k]) * t for k in range(3))))
    return out


def _triangle_normal(t):
    return _normalized(_cross(_sub(t[2], t[0]), _sub(t[1], t[0])))


def _ray_triangle(origin, direction, t):
    """the ray's parameter where it meets triangle t (Moller and Trumbore),
    or None"""
    e1, e2 = _sub(t[1], t[0]), _sub(t[2], t[0])
    p = _cross(direction, e2)
    det = _dot(e1, p)
    if abs(det) < 1e-12:
        return None
    inv = 1.0 / det
    s = _sub(origin, t[0])
    u = _dot(s, p) * inv
    if u < -1e-6 or u > 1.0 + 1e-6:
        return None
    q = _cross(s, e1)
    v = _dot(direction, q) * inv
    if v < -1e-6 or u + v > 1.0 + 1e-6:
        return None
    return _dot(e2, q) * inv


def _point_triangle_distance(p, t):
    """a point's distance to a triangle (its plane inside, else its nearest edge)"""
    n = _normalized(_cross(_sub(t[1], t[0]), _sub(t[2], t[0])))
    d = _dot(_sub(p, t[0]), n)
    foot = _sub(p, _scale(n, d))
    inside = True
    for i in range(3):
        a, b = t[i], t[(i + 1) % 3]
        if _dot(_cross(_sub(b, a), _sub(foot, a)), n) < 0.0:
            inside = False
            break
    if inside:
        return abs(d)
    best = math.inf
    for i in range(3):
        a, b = t[i], t[(i + 1) % 3]
        ab = _sub(b, a)
        k = max(0.0, min(1.0, _dot(_sub(p, a), ab) / max(_dot(ab, ab), 1e-12)))
        c = _add(a, _scale(ab, k))
        best = min(best, math.sqrt(_dot(_sub(p, c), _sub(p, c))))
    return best


class Decal:
    """a permanent decal's definition as the converter needs it"""

    def __init__(self, tag, flags, kind, radius, blend, bitmap, colour, intensity):
        self.tag, self.flags, self.kind, self.radius = tag, flags, kind, radius
        self.blend, self.bitmap, self.colour, self.intensity = blend, bitmap, colour, intensity
        # its bitmap's height over its width (preserve aspect)
        self.aspect = 1.0


def read_definition(xmap, defs, tag):
    """a decal tag's fields (None when it has no 2D bitmap to lay)"""
    fields = {f.name: o for o, f in defs.fields("Decal")}
    raw = xmap.read(tag.address, defs.size("Decal"))
    flags = struct.unpack_from("<H", raw, fields["flags"])[0]
    kind = struct.unpack_from("<h", raw, fields["type"])[0]
    lower, upper = struct.unpack_from("<2f", raw, fields["radius"])
    blend = struct.unpack_from("<h", raw, fields["framebuffer blend function"])[0]
    bitmap = xmap.tag(struct.unpack_from("<I", raw, fields["map"] + 12)[0])
    colour = tuple((a + b) / 2 for a, b in zip(struct.unpack_from("<3f", raw, fields["color lower bounds"]),
                                                struct.unpack_from("<3f", raw, fields["color upper bounds"])))
    intensity = sum(struct.unpack_from("<2f", raw, fields["intensity"])) / 2
    following = xmap.tag(struct.unpack_from("<I", raw, fields["next decal in chain"] + 12)[0])
    # (a radius between two bounds: Halo picks one at random, seeded by the
    # decal's place; the middle here -- every stock permanent decal has one)
    radius = (lower + upper) / 2 if upper > 0.0 else lower
    if bitmap is None or bitmap.group_name != "bitm" or not 0 <= kind < len(WRAP_ANGLE) or \
            not (math.isfinite(radius) and radius > 0.0):
        return None, following
    return Decal(tag, flags, kind, radius, blend, bitmap, colour, intensity), following


def runtime_decals(xmap, defs, bsp_tag):
    """the BSP's permanent decals: (decal tag, position, direction) each, the
    palette entry read as the int16 it is"""
    sc = {f.name: o for o, f in defs.fields("Scenario")}
    sdp = {f.name: o for o, f in defs.fields("ScenarioDecalPalette")}
    bsp = {f.name: o for o, f in defs.fields("ScenarioStructureBSP")}
    rd = {f.name: o for o, f in defs.fields("ScenarioStructureBSPRuntimeDecal")}
    palette_count, palette_pointer = struct.unpack("<iI", xmap.read(xmap.scenario.address + sc["decal palette"], 8))
    palette_size = defs.size("ScenarioDecalPalette")
    palette = []
    for i in range(max(0, palette_count)):
        raw = xmap.read(palette_pointer + i * palette_size, palette_size)
        palette.append(xmap.tag(struct.unpack_from("<I", raw, sdp["reference"] + 12)[0]))
    count, pointer = struct.unpack("<iI", xmap.read(bsp_tag.address + bsp["runtime decals"], 8))
    size = defs.size("ScenarioStructureBSPRuntimeDecal")
    out = []
    for i in range(max(0, count)):
        raw = xmap.read(pointer + i * size, size)
        position = struct.unpack_from("<3f", raw, rd["position"])
        index = struct.unpack_from("<h", raw, rd["decal type"])[0]
        yaw, pitch = struct.unpack_from("<bb", raw, rd["yaw"])
        if not 0 <= index < len(palette) or palette[index] is None or palette[index].group_name != "deca":
            continue
        # (structure_decals_update: yaw over 127, pitch over 254, of pi)
        yaw, pitch = yaw * math.pi / 127.0, pitch * math.pi / 254.0
        direction = (math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), math.sin(pitch))
        out.append((palette[index], position, direction))
    return out


def decal_image(xmap, defs, bitmap):
    """a decal bitmap's first image as RGBA, at most 256 a side, and its
    height over its width (preserve aspect)"""
    images = bitmap_images(xmap, bitmap, defs)
    if not images:
        return None, 1.0
    aspect = images[0].height / images[0].width if images[0].width > 0 else 1.0
    try:
        image = decode(xmap, images[0], 256).convert("RGBA")
    except ValueError:
        return None, aspect
    return image, aspect


def texture_size(width_units, height_units):
    """a decal's texture's texels a side for its extent (units):
    TEXELS_PER_UNIT, powers of two from 8 to 256, at most DECAL_TEXELS"""
    def side(units):
        return 1 << max(3, min(8, round(math.log2(max(1e-3, units * TEXELS_PER_UNIT)))))
    width, height = side(width_units), side(height_units)
    while width * height > DECAL_TEXELS:
        if width >= height:
            width //= 2
        else:
            height //= 2
    return width, height


def ink_texture(image, blend, size, gain=1.0):
    """the decal's ink as IA8 levels (16 of brightness, 16 of coverage) at
    size (texture_size), and the ink's colour: as decal_bank.py's marks
    (material_ink: Halo's add, multiply and the others as ink laid over the
    surface; the colour on the vertices), the coverage x gain (at most 1:
    ADD_BLEND). Returns an "LA" image (levels times 17) and the colour
    (0..1, the gain's leaving it as it is)"""
    width, height = size
    # (the colour and the alpha resized apart: PIL resizes RGBA premultiplied)
    rgb = image.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    alpha = image.getchannel("A").resize((width, height), Image.Resampling.LANCZOS)
    ink = material_ink(Image.merge("RGBA", (*rgb.split(), alpha)), blend)
    pixels = list(ink.getdata())
    weights, hue = 0.0, [0.0, 0.0, 0.0]
    for r, g, b, a in pixels:
        value = max(r, g, b)
        if value:
            for k, c in enumerate((r, g, b)):
                hue[k] += c * a
            weights += a * value
    tint = (1.0, 1.0, 1.0)
    if weights:
        top = max(hue) or 1.0
        tint = tuple(max(0.0, min(1.0, c / top)) for c in hue)
    levels = [(min(15, round(max(p[:3]) / 255 * 15)), min(15, round(min(255.0, p[3] * gain) / 255 * 15)))
              for p in pixels]
    # (texels with no coverage take the others' mean brightness: no dark
    # fringe from the filter at the ink's edge)
    visible = [i for i, a in levels if a]
    fill = round(sum(visible) / len(visible)) if visible else 0
    out = Image.new("LA", (width, height))
    out.putdata([((i if a else fill) * 17, a * 17) for i, a in levels])
    return out, tint


def lay_decal(decal, position, direction, triangles):
    """the decal's polygons on the level's triangles: (index of the triangle
    it lies on, [(position, (u, v))...]) each, or [] when its ray meets no
    surface. triangles: (positions, normal, layer) of each render triangle
    a decal can lie on"""
    ray = _scale(direction, RAY_LENGTH)
    best, hit = None, None
    lo = [min(position[k], position[k] + ray[k]) - EPSILON for k in range(3)]
    hi = [max(position[k], position[k] + ray[k]) + EPSILON for k in range(3)]
    for i, (t, n, _) in enumerate(triangles):
        if any(max(p[k] for p in t) < lo[k] or min(p[k] for p in t) > hi[k] for k in range(3)):
            continue
        # (front faces only: collision_test_vector's front-facing test)
        if _dot(n, ray) >= 0.0:
            continue
        s = _ray_triangle(position, ray, t)
        if s is not None and 0.0 <= s <= 1.0 and (best is None or s < best):
            best, hit = s, i
    if hit is None:
        return []
    normal = triangles[hit][1]
    point = _add(position, _scale(ray, best))
    axes = decal_axes(normal, direction, decal.flags)
    if axes is None:
        return []
    forward, left = axes
    aspect = decal.aspect if decal.flags & PRESERVE_ASPECT else 1.0
    x0, x1, y0, y1 = -decal.radius, decal.radius, -aspect * decal.radius, aspect * decal.radius
    corners3 = [_add(point, _add(_scale(forward, x), _scale(left, y))) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    axis = projection_axis(normal)
    corners = [_project(c, axis) for c in corners3]
    u_axis = (corners[1][0] - corners[0][0], corners[1][1] - corners[0][1])
    v_axis = (corners[3][0] - corners[0][0], corners[3][1] - corners[0][1])
    area = _cross2(u_axis, v_axis)
    if abs(area) < EPSILON:
        return []
    # (the rectangle counter-clockwise in 2D: _clip keeps the left side)
    ring = corners if area > 0.0 else corners[::-1]
    reach = decal.radius * max(1.0, aspect) * EXCLUSION_RADIUS
    wrap = math.cos(math.radians(WRAP_ANGLE[decal.kind]))
    plane_d = _dot(normal, point)

    # the surfaces Halo's queue reaches: the hit one, then those sharing an
    # edge with one reached, while that edge is within the exclusion sphere
    # (decal_clip_to_surface: whatever their angle); it lays the decal on
    # those within its wrap angle. A surface on the hit one's plane is taken
    # too (the render mesh's split triangles need not share whole edges)
    def key(p):
        return tuple(round(c / WELD) for c in p)
    near = [i for i, (t, n, _) in enumerate(triangles)
            if all(min(p[k] for p in t) <= point[k] + reach and max(p[k] for p in t) >= point[k] - reach
                   for k in range(3)) and _point_triangle_distance(point, t) <= reach]
    by_edge = {}
    for i in near:
        t = triangles[i][0]
        for a in range(3):
            edge = frozenset((key(t[a]), key(t[(a + 1) % 3])))
            by_edge.setdefault(edge, []).append(i)
    reached, queue = {hit}, [hit]
    while queue:
        i = queue.pop()
        t = triangles[i][0]
        for a in range(3):
            for j in by_edge.get(frozenset((key(t[a]), key(t[(a + 1) % 3]))), ()):
                if j not in reached:
                    reached.add(j)
                    queue.append(j)
    for i in near:
        t, n, _ = triangles[i]
        if i not in reached and _dot(n, normal) > 0.999 and \
                max(abs(_dot(normal, p) - plane_d) for p in t) <= COPLANAR:
            reached.add(i)
    out = []
    for i in sorted(reached):
        t, n, _ = triangles[i]
        if _dot(n, normal) < wrap:
            continue
        polygon = [(_project(p, axis), p) for p in t]
        # (the triangle counter-clockwise in 2D, as the rectangle)
        if _cross2(_sub2(polygon[1][0], polygon[0][0]), _sub2(polygon[2][0], polygon[0][0])) < 0.0:
            polygon = polygon[::-1]
        for k in range(4):
            polygon = _clip(polygon, ring[k], ring[(k + 1) % 4])
            if len(polygon) < 3:
                break
        if len(polygon) < 3:
            continue
        # (a corner of the triangle on the rectangle's edge comes out twice)
        polygon = [q for k, q in enumerate(polygon)
                   if max(abs(a - b) for a, b in zip(q[1], polygon[k - 1][1])) > EPSILON]
        if len(polygon) < 3 or abs(sum(_cross2(polygon[k - 1][0], q[0]) for k, q in enumerate(polygon))) < EPSILON:
            continue
        points = []
        for p2, p3 in polygon:
            vector = (p2[0] - corners[0][0], p2[1] - corners[0][1])
            u = _cross2(vector, v_axis) / area
            v = -_cross2(vector, u_axis) / area
            points.append((p3, (min(1.0, max(0.0, u)), min(1.0, max(0.0, v)))))
        # (back to the triangle's own winding)
        if _cross2(_sub2(_project(t[1], axis), _project(t[0], axis)),
                   _sub2(_project(t[2], axis), _project(t[0], axis))) < 0.0:
            points = points[::-1]
        out.append((i, points))
    return out


def _sub2(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _on_grid(p, scale):
    """a position as the level file keeps it (level.py write: to 1/scale)"""
    return tuple(int(round(c * scale)) / scale for c in p)


def lift_decal(polygons, triangles, scale):
    """a decal's polygons (lay_decal) lifted off their surfaces so that,
    once the file rounds both to 1/scale, every corner of the decal lies in
    front of the surface under it (LIFT_STEP, LIFT_CLEAR, LIFT_MOST), all
    along one direction: its surfaces' normals' mean, weighted by the
    pieces' areas (each piece rises at least the lift x the cosine of its
    surface's angle to it -- at most the decal's wrap angle, 40 degrees).
    Returns the polygons, the lift and the least distance (units) of a
    rounded corner in front of its rounded surface (None: no surface tested)"""
    planes = {}
    for i, _ in polygons:
        t, n, _ = triangles[i]
        r = [_on_grid(p, scale) for p in t]
        rounded = _normalized(_cross(_sub(r[2], r[0]), _sub(r[1], r[0])))
        if _dot(rounded, n) < 0.0:
            rounded = _scale(rounded, -1.0)
        # (a surface the rounding folds flat or tilts past LIFT_TILT -- a
        # sliver: no lift clears it -- is left out of the test)
        if _dot(rounded, n) >= LIFT_TILT:
            planes[i] = (r[0], rounded)
    direction = (0.0, 0.0, 0.0)
    for i, points in polygons:
        area = 0.0
        for k in range(1, len(points) - 1):
            c = _cross(_sub(points[k][0], points[0][0]), _sub(points[k + 1][0], points[0][0]))
            area += math.sqrt(_dot(c, c)) / 2
        direction = _add(direction, _scale(triangles[i][1], area))
    direction = _normalized(direction)
    if _dot(direction, direction) < 0.5:
        direction = triangles[polygons[0][0]][1]
    steps = int(round(LIFT_MOST / LIFT_STEP))
    closest = None
    for k in range(steps + 1):
        lift = k * LIFT_STEP
        lifted = [(i, [(_add(p, _scale(direction, lift)), uv) for p, uv in points]) for i, points in polygons]
        distances = [_dot(_sub(_on_grid(p, scale), planes[i][0]), planes[i][1])
                     for i, points in lifted if i in planes for p, _ in points]
        closest = min(distances) if distances else None
        if closest is None or closest >= LIFT_CLEAR:
            break
    return lifted, lift, closest


def surface_colour(builder, info):
    """a level triangle's mean colour as the N64 draws it (0..1 a channel):
    its texture's mean (Texture.colour: doubled where Halo doubles texture x
    light) x its vertices' mean light x its material's tint"""
    material = info[0]
    texture = builder.materials[material][0]
    mean = builder.textures[texture].colour if texture >= 0 else (1.0, 1.0, 1.0)
    tint = builder.material_tint[material]
    return tuple(min(1.0, m * sum(v[3][k] for v in info[1:4]) / 3.0 * t) for k, (m, t) in enumerate(zip(mean, tint)))


def _area(points):
    total = (0.0, 0.0, 0.0)
    for k in range(1, len(points) - 1):
        total = _add(total, _cross(_sub(points[k], points[0]), _sub(points[k + 1], points[0])))
    return 0.5 * math.sqrt(_dot(total, total))


def bake_permanent_decals(builder, surface_info, bsp_tag, nearer, transparent, blended, adding):
    """the BSP's permanent decals laid on the level's triangles (lay_decal)
    as triangles of materials of their own, added to the surfaces they lie
    on (so drawn with those surfaces' clusters). nearer: the nearer layer
    bit (MATERIAL_NEARER) and the layers' mask; transparent: the
    transparent material's flag; blended: the flags of the materials no
    decal lies on; adding: an added decal's material's flag (ADD_BLEND:
    its texture the coverage alone, its colour the vertices'). The
    materials a decal lies on are drawn first (builder.draw_first), then the
    decals, then the other opaque materials -- so a surface in front of a
    decal, within the nearer layer's reach, is drawn over it. Not so one of
    a material that carries decals elsewhere: its edge can lose a pixel to a
    decal behind it (with exact depths 8 to 31 pixels in 3,000 views of
    Boarding Action or Sidewinder; with no layer the same decals would lose
    490 to 5,500 pixels to their walls). Returns counts"""
    from .level import POSITION_SCALE
    material_nearer, nearer_layers = nearer
    xmap, defs = builder.map, builder.defs
    decals = runtime_decals(xmap, defs, bsp_tag)
    stats = {"decals": len(decals), "baked": 0, "triangles": 0, "textures": 0, "texture bytes": 0, "missed": 0,
             "most lift": 0.0, "closest": None}
    if not decals:
        return stats
    # the triangles a decal can lie on: opaque ones (what is blended has no
    # collision of Halo's or is water: a decal is not laid on it)
    triangles, homes, colours = [], [], []
    for s, infos in enumerate(surface_info):
        for info in infos or ():
            flags = builder.materials[info[0]][1]
            if flags & blended:
                continue
            positions = tuple(tuple(v[0]) for v in info[1:4])
            n = _triangle_normal(positions)
            if _dot(n, n) < 0.5:
                continue
            # (the front face's normal: the vertices' normals say which side)
            if _dot(n, _add(_add(info[1][1], info[2][1]), info[3][1])) < 0.0:
                n = _scale(n, -1.0)
            triangles.append((positions, n, (flags & nearer_layers) // material_nearer))
            homes.append((s, info[0]))
            colours.append(surface_colour(builder, info))
    definitions, images, tints, textures, materials = {}, {}, {}, {}, {}
    # first every decal laid (an added decal: its surfaces' mean colour and
    # the gain it needs), then the textures and triangles
    laid = []
    for tag, position, direction in decals:
        chain, seen = tag, set()
        while chain is not None and chain.index not in seen and len(seen) < CHAIN:
            seen.add(chain.index)
            if chain.index not in definitions:
                definitions[chain.index] = read_definition(xmap, defs, chain)
            decal, following = definitions[chain.index]
            chain = following if following is not None and following.group_name == "deca" else None
            if decal is None or decal.flags & WATER_EFFECT:
                continue
            if decal.bitmap.index not in images:
                images[decal.bitmap.index] = decal_image(xmap, defs, decal.bitmap)
            image, decal.aspect = images[decal.bitmap.index]
            if image is None:
                continue
            aspect = decal.aspect if decal.flags & PRESERVE_ASPECT else 1.0
            size = texture_size(2.0 * decal.radius, 2.0 * decal.radius * aspect)
            key = (decal.bitmap.index, size, decal.blend)
            if key not in tints:
                tints[key] = ink_texture(image, decal.blend, size)[1]
            polygons = lay_decal(decal, position, direction, triangles)
            if not polygons:
                stats["missed"] += 1
                continue
            polygons, lift, closest = lift_decal(polygons, triangles, POSITION_SCALE)
            stats["most lift"] = max(stats["most lift"], lift)
            if closest is not None:
                stats["closest"] = closest if stats["closest"] is None else min(stats["closest"], closest)
            stats["baked"] += 1
            colour = tuple(max(0.0, min(1.0, t * c * decal.intensity)) for t, c in zip(tints[key], decal.colour))
            under, gain = None, 1.0
            if decal.blend == ADD_BLEND:
                # (the surfaces' mean colour under it, by area)
                weight, total = 0.0, [0.0, 0.0, 0.0]
                for i, points in polygons:
                    a = _area([p for p, uv in points])
                    weight += a
                    total = [u + a * c for u, c in zip(total, colours[i])]
                if weight > 0.0:
                    under = tuple(u / weight for u in total)
                    # (to an eighth: decals on like walls share a texture)
                    gain = min(ADD_GAIN, math.ceil(add_gain(colour, under) * 8.0 - 1e-6) / 8.0)
            laid.append((decal, image, size, key, polygons, colour, under, gain))
    # an added decal's gains: those its bitmap's decals need, ADD_GAINS at
    # most (more: the largest, and the largest of the rest that needs no
    # more than the middle of the two ends; each decal the least that is at
    # least its own)
    groups = {}
    for decal, image, size, key, polygons, colour, under, gain in laid:
        if under is not None:
            groups.setdefault(key, set()).add(gain)
    for key, gains in groups.items():
        gains = sorted(gains)
        if len(gains) > ADD_GAINS:
            low = [g for g in gains if g <= (gains[0] + gains[-1]) / 2.0]
            gains = sorted({low[-1], gains[-1]})
        groups[key] = gains
    added, hosts = [], set()
    for decal, image, size, key, polygons, colour, under, gain in laid:
        if under is not None:
            gain = next(g for g in groups[key] if g >= gain)
            tkey = key + (gain,)
            if tkey not in textures:
                textures[tkey] = builder.decal_texture(coverage_texture(image, decal.blend, size, gain), (1.0, 1.0, 1.0),
                                                       "I4")
                stats["textures"] += 1
                stats["texture bytes"] += size[0] * size[1] // 2
                stats["most gain"] = max(stats.get("most gain", 1.0), gain)
            index = textures[tkey][0]
            # (Halo adds it: the ink / gain + the surface's mean, at most 1)
            colour = tuple(min(1.0, c / gain + u) for c, u in zip(colour, under))
            flags = transparent | adding
        else:
            if key not in textures:
                textures[key] = builder.decal_texture(*ink_texture(image, decal.blend, size))
                stats["textures"] += 1
                stats["texture bytes"] += size[0] * size[1]
            index = textures[key][0]
            flags = transparent
        for i, points in polygons:
            s, host = homes[i]
            hosts.add(host)
            # a layer above the surface it lies on (a panel's own layer
            # and one more), at most LAYERS
            layer = min(LAYERS, triangles[i][2] + 1)
            mkey = (index, layer, colour)
            if mkey not in materials:
                materials[mkey] = builder.add_material(index, flags | layer * material_nearer, 1.0, None, (1.0, 1.0),
                                                       colour)
            normal = triangles[i][1]
            verts = [(p, normal, uv, (1.0, 1.0, 1.0), None) for p, uv in points]
            for k in range(1, len(verts) - 1):
                added.append((s, (materials[mkey], verts[0], verts[k], verts[k + 1])))
    stats["hosts"] = builder.draw_first(hosts)
    for s, triangle in added:
        surface_info[s] = list(surface_info[s]) + [triangle]
    stats["triangles"] = len(added)
    stats["materials"] = len(materials)
    return stats
