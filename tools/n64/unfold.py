"""Finding the boxes that a model's low level of detail folds to a spike.

Halo draws a model's low level only when the model is small on the screen (the
Warthog's under 80 pixels: models.c render_model, detail_cutoff_pixels). In it
the air intake on the Warthog's hood, a small box that no triangle joins to the
hull, has one corner in the place of the two corners of its front edge: from
close by it is a spike.
The N64 draws the low level from close by too (models.py LOD_PREFERENCE), so
such a piece is taken from the medium level instead.

folded_pieces(vertices, triangles, finer, finer_triangles) compares a part of
the low level with the medium level's part of the same shader. Vertices are
(node, position in node space, ...) tuples, triangles vertex index triples. A
piece (triangles joined by their corners' places) is folded when the finer part
has a piece with the same corners, except that some of its edges have both
ends where the low piece has one corner, in the edge's middle. Any other
difference is not a fold, and the piece is not returned.
"""

import math

# a folded corner lies in its edge's middle to this share of the edge's length
MIDDLE_TOLERANCE = 0.02


def corner(vertex):
    """a vertex's place (its node, its position there), whatever its texture
    coordinates and normal"""
    return (vertex[0], *(round(c, 4) + 0.0 for c in vertex[1]))


def pieces(vertices, triangles):
    """the triangles in groups joined by their corners' places: [(corners,
    triangles)]"""
    parent = {}

    def root(c):
        parent.setdefault(c, c)
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    for triangle in triangles:
        first, *others = (root(corner(vertices[i])) for i in triangle)
        for other in others:
            parent[root(other)] = root(first)
    found = {}
    for triangle in triangles:
        corners, members = found.setdefault(root(corner(vertices[triangle[0]])), (set(), []))
        corners.update(corner(vertices[i]) for i in triangle)
        members.append(triangle)
    return list(found.values())


def folds(low, finer, edges):
    """whether the corners `low` are the corners `finer`, some of its `edges`
    folded to their middle"""
    folded = low - finer
    ends = finer - low
    if not folded:
        return False
    for a, b in edges:
        if a not in ends or b not in ends:
            continue
        # (over the node too: no place of another node is near)
        middle = [(x + y) / 2 for x, y in zip(a, b)]
        near = [c for c in folded if math.dist(c, middle) <= MIDDLE_TOLERANCE * math.dist(a, b)]
        if near:
            folded = folded - {near[0]}
            ends = ends - {a, b}
    return not folded and not ends


def folded_pieces(vertices, triangles, finer, finer_triangles):
    """the folded pieces of a part: [(the piece's corners, the piece's
    triangles, the finer piece's triangles)]"""
    found = []
    whole = pieces(finer, finer_triangles)
    for corners, members in pieces(vertices, triangles):
        for finer_corners, finer_members in whole:
            # (no corner in common, no fold: the edges are not needed)
            edges = {tuple(sorted((corner(finer[t[i]]), corner(finer[t[(i + 1) % 3]]))))
                     for t in finer_members for i in range(3)} if corners & finer_corners else ()
            if folds(corners, finer_corners, edges):
                found.append((corners, members, finer_members))
                break
    return found
