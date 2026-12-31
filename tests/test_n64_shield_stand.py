"""A Covenant shield stand whose shield is down (tools/n64/models.py
PERMUTATION_NO_SHIELD): written from a made-up model (no game data) and read
back as the renderer draws it."""

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tools.n64 import models

METAL, SHIELD, OTHER = 0, 1, 2
FLAGS = {METAL: 0, SHIELD: models.MATERIAL_SHIELD | models.MATERIAL_BLEND, OTHER: models.MATERIAL_BLEND}
LEVELS = ("super low", "low", "medium", "high", "super high")
# (each made-up structure's size, its fields 16 bytes apart)
SIZE = 0x200


class Offsets(dict):
    def __missing__(self, name):
        self[name] = 16 * len(self)
        return self[name]


class Stand(models.ModelConverter):
    """a model of one region and these geometries (each its parts' shaders); its permutations' geometries at each
    level of detail (LEVELS)"""

    def __init__(self, geometries, permutations, cutoff=0.0):
        self.offsets = {}
        self.memory, self.end = bytearray(0x20000), SIZE
        self.defs = SimpleNamespace(size=lambda name: SIZE)
        self.map = SimpleNamespace(read=lambda address, size: bytes(self.memory[address:address + size]))
        self.position_scales, self.extra_flags, self.budgets, self.lod_preferences = {}, {}, {}, {}
        self.first_person, self.units, self.hands, self.no_far, self.far_trees = set(), set(), set(), {7}, set()
        self.reduce_open_shapes, self.first_person_texture_scale = False, 1.0
        self.first_person_graphs, self.scale_shifts, self.node_counts, self.displays = {}, {}, {}, {}
        model, part, permutation = self.f("Model"), self.f("ModelGeometryPart"), self.f("ModelRegionPermutation")
        at = self.put(model["shaders"], 32, len(FLAGS))
        for shader in FLAGS:
            struct.pack_into("<I", self.memory, at + 32 * shader + 12, shader)
        at = self.put(model["geometries"], SIZE, len(geometries))
        for i, shaders in enumerate(geometries):
            parts = self.put(at + i * SIZE + self.f("ModelGeometry")["parts"], SIZE, len(shaders))
            for p, shader in enumerate(shaders):
                struct.pack_into("<h", self.memory, parts + p * SIZE + part["shader index"], shader)
        region = self.put(model["regions"], SIZE, 1)
        at = self.put(region + self.f("ModelRegion")["permutations"], SIZE, len(permutations))
        for i, levels in enumerate(permutations):
            for level, geometry in zip(LEVELS, levels):
                struct.pack_into("<h", self.memory, at + i * SIZE + permutation[level], geometry)
        for level in LEVELS:
            struct.pack_into("<f", self.memory, model[level + " detail cutoff"], cutoff)

    def put(self, block, size, count):
        """room for a block's elements; its count and address written"""
        at, self.end = self.end, self.end + size * count
        struct.pack_into("<iI", self.memory, block, count, at)
        return at

    def f(self, name):
        return self.offsets.setdefault(name, Offsets())

    def object_models(self):
        return [SimpleNamespace(index=7, address=0, name="stand")]

    def use_small_textures(self, small):
        pass

    def shader_texture(self, datum, v_floor=None):
        return datum, FLAGS[datum], None

    def part_triangle_count(self, address):
        return 1

    def convert_part(self, address, nodes, u, v, shaders, batches, vertices, indices, keep, detail, hands):
        """one triangle"""
        shader = struct.unpack_from("<h", self.memory, address + self.f("ModelGeometryPart")["shader index"])[0]
        batches.append((*shaders[shader][:2], [(0, 0, 2, len(vertices) // 32)], 1, len(indices)))
        vertices += bytes(32)
        indices += bytes(3)

    def drawn(self):
        """each permutation's batches' textures, as the renderer draws them from the written file"""
        with tempfile.TemporaryDirectory() as folder:
            self.textures = SimpleNamespace(slides={}, map_name="stand", out_dir=Path(folder), textures=[
                SimpleNamespace(name=f"m{i}", width=32, height=32) for i in FLAGS])
            self.write(Path(folder) / "stand.mdl")
            data = (Path(folder) / "stand.mdl").read_bytes()
        count = struct.unpack_from(">I7H", data, 4)[4]
        permutations, geometries, batches = struct.unpack_from(">7I", data, 24)[3:6]
        drawn = []
        for permutation in struct.unpack_from(f">{count}h", data, permutations):
            no_shield = permutation & models.PERMUTATION_NO_SHIELD
            first, n = struct.unpack_from(">HH", data, geometries + 4 * (permutation & ~models.PERMUTATION_NO_SHIELD))
            records = [struct.unpack_from(">hH", data, batches + 12 * b) for b in range(first, first + n)]
            drawn.append([texture for texture, flags in records if not (no_shield and flags & models.MATERIAL_SHIELD)])
        return drawn


class ShieldStand(unittest.TestCase):
    def test_the_off_permutation_draws_no_shield(self):
        """"~shield_off" has the shield at every level but super high, the one Halo draws this model at"""
        self.assertEqual(Stand([(METAL, SHIELD), (METAL,)], [(0, 0, 0, 0, 0), (0, 0, 0, 0, 1)]).drawn(),
                         [[METAL, SHIELD], [METAL]])

    def test_a_model_with_other_levels_keeps_its_shield(self):
        """drawn at its lower levels too (its cutoffs not 0)"""
        self.assertEqual(Stand([(METAL, SHIELD), (METAL,)], [(0, 0, 0, 0, 0), (0, 0, 0, 0, 1)], cutoff=20.0).drawn(),
                         [[METAL, SHIELD], [METAL, SHIELD]])

    def test_a_super_high_geometry_of_another_shader_keeps_the_shield(self):
        """the powerups' overshield: in place of the shield another shader, not nothing"""
        self.assertEqual(Stand([(METAL, SHIELD), (METAL, OTHER)], [(0, 0, 0, 0, 1)]).drawn(), [[METAL, SHIELD]])


if __name__ == "__main__":
    unittest.main()
