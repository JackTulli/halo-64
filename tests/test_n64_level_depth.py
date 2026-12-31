"""The level's depth keeps step with the objects': the renderer's projection
through the RSP's fixed-point products. Without retail data."""
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RENDERER = Path(__file__).parents[1] / "port/n64/src/n64_render.c"
CC = shutil.which(os.environ.get("CC", "cc"))
NEAR, FAR = 0.0625, 200.0
UNIT = 64.0  # WORLD_SCALE
STEPS = 32767.5

HARNESS = r"""
#include <stdio.h>
typedef struct { struct { float m[4][4]; } matProj; } T3DViewport;
%s
int main(void)
{
	/* (as t3d_viewport_set_perspective leaves it) */
	float near = %f, far = %f;
	T3DViewport viewport = {0};

	viewport.matProj.m[2][2] = (far + near) / (near - far);
	viewport.matProj.m[2][3] = -1.f;
	viewport.matProj.m[3][2] = -2.f * far * near / (far - near);
	printf("%%.9g %%.9g ", viewport.matProj.m[2][2], viewport.matProj.m[3][2]);
	depth_from_w(&viewport, near);
	printf("%%.9g %%.9g %%.9g", viewport.matProj.m[2][2], viewport.matProj.m[3][2], viewport.matProj.m[2][3]);
}
"""


def fixed(value):
    """16.16, as tiny3d makes it"""
    return int(value * 65536)


def camera(eye, yaw, pitch):
    """the camera's axes (right, up, back) and its matrix, a row a coordinate"""
    ahead = (math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), math.sin(pitch))
    right = (math.sin(yaw), -math.cos(yaw), 0.0)
    up = tuple(right[(k + 1) % 3] * ahead[(k + 2) % 3] - right[(k + 2) % 3] * ahead[(k + 1) % 3] for k in range(3))
    axes = right, up, tuple(-v for v in ahead)
    return ahead, right, up, [[a[k] for a in axes] + [0.0] for k in range(3)] + [
        [-sum(a[k] * eye[k] for k in range(3)) for a in axes] + [1.0]]


def corner(matrix, point, row, part=1.0):
    """a level's vertex in clip space (z, w), 16.16: the projection's z row (its
    terms by w's and by 1), all of it times part (fit_projection), times the
    camera, each product's low bits cut; times the vertex's place in the map"""
    by_z, by_one = row
    z, w = 0, 0
    for place, (_, _, back, one) in zip((*point, 1), matrix):
        z += place * ((fixed(back) * fixed(by_z * part) >> 16) + (fixed(one) * fixed(by_one * part) >> 16))
        w += place * (fixed(back) * fixed(-part) >> 16)
    return z, w


def body(matrix, point, row, part=1.0):
    """the same place as an object's middle: camera times place comes first,
    from the processor, and is cut once"""
    by_z, by_one = row
    back = sum(point[k] * fixed(matrix[k][2]) for k in range(3)) + fixed(matrix[3][2])
    return (back * fixed(by_z * part) >> 16) + fixed(by_one * part), back * fixed(-part) >> 16


def screen_depth(z, w, part=1.0):
    """the RSP's depth of a vertex, in steps, and how far the cut of w alone
    can move it: z is times 65535 / 65536, w times a gain of few bits
    (rsp_tiny3d.S NORM_SCALE_W, t3d.c normWScale)"""
    gain = round(65535 * 2 / ((NEAR + FAR) * UNIT * part))
    z, w = z * 0xFFFF >> 16, w * gain >> 16
    return z / w * gain / 4 + 16383, 16384 / w


@unittest.skipUnless(CC, "a C compiler")
class LevelDepthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = RENDERER.read_text(encoding="latin-1")
        cls.source = source
        assert float(re.search(r"^#define WORLD_SCALE ([\d.]+)", source, re.M)[1]) == UNIT
        code = source[source.index("static void depth_from_w("):].split("\n}\n")[0] + "\n}\n"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "part.c")
            path.write_text(HARNESS % (code, NEAR * UNIT, FAR * UNIT))
            subprocess.run([CC, "-std=gnu11", "-w", "-o", str(path.with_suffix("")), str(path)], check=True)
            values = subprocess.run([path.with_suffix("")], check=True, capture_output=True, text=True).stdout.split()
        cls.usual, cls.ours, cls.by_w = tuple(map(float, values[:2])), tuple(map(float, values[2:4])), float(values[4])

    def worst(self, row, nearest, farthest, part=1.0):
        """at places all over a map: the most steps between a corner of the
        level and an object there, and between that corner and the exact depth
        (less what the cut of w explains)"""
        numbers, apart, off = random.Random(3), 0.0, 0.0
        for _ in range(3000):
            eye = [numbers.uniform(-150, 150) * UNIT, numbers.uniform(-150, 150) * UNIT, numbers.uniform(-10, 10) * UNIT]
            ahead, right, up, matrix = camera(eye, numbers.uniform(0, 6.3), numbers.uniform(-1, 1))
            distance, aside, above = numbers.uniform(nearest, farthest) * UNIT, numbers.uniform(-.6, .6), numbers.uniform(-.4, .4)
            point = [round(eye[k] + distance * (ahead[k] + aside * right[k] + above * up[k])) for k in range(3)]
            distance = sum((point[k] - eye[k]) * ahead[k] for k in range(3))
            exact = ((row[1] / distance - row[0]) * 0.5 + 0.5) * STEPS
            level, slack = screen_depth(*corner(matrix, point, row, part), part)
            thing, _ = screen_depth(*body(matrix, point, row, part), part)
            apart, off = max(apart, abs(level - thing)), max(off, abs(level - exact) - slack)
        return apart, off

    def test_the_level_and_the_objects_have_one_depth(self):
        self.assertLess(self.worst(self.ours, 4, 7)[0], 0.5)
        self.assertLess(self.worst(self.ours, 10, 100)[0], 0.5)
        # (the fault: with the far plane's term they are a dozen steps apart)
        self.assertGreater(self.worst(self.usual, 4, 7)[0], 10)
        self.assertGreater(self.worst(self.usual, 10, 100)[0], 4)

    def test_a_smaller_projection(self):
        """a scope's, halved (fit_projection): not one depth, but nearer to it"""
        self.assertLess(self.worst(self.ours, 4, 7, 0.5)[0], 8)
        self.assertGreater(self.worst(self.usual, 4, 7, 0.5)[0], 16)

    def test_the_level_is_where_the_processor_says(self):
        """(but for the cut of w: some 5 steps at 5 units, 1 at 25)"""
        self.assertLess(self.worst(self.ours, 4, 7)[1], 1)
        self.assertLess(self.worst(self.ours, 10, 100)[1], 1)
        self.assertGreater(self.worst(self.usual, 4, 7)[1], 6)

    def test_the_cpu_has_the_same_depth(self):
        """(its formula, with a far plane that is as good as none)"""
        far = float(re.search(r"^#define NO_FAR_PLANE (\S+)f$", self.source, re.M)[1])
        self.assertIn("view->z_far = first_person ? 16.f : NO_FAR_PLANE;", self.source)
        self.assertEqual(self.ours[0], self.by_w)
        for distance in (0.1, 1.0, 5.0, 60.0, 400.0):
            cpu = (far + NEAR) / (far - NEAR) - 2 * far * NEAR / (far - NEAR) / distance
            rsp = -self.ours[0] + self.ours[1] / UNIT / distance
            self.assertAlmostEqual(cpu * STEPS / 2, rsp * STEPS / 2, delta=0.1)

    def test_the_far_hills_stay_behind_the_level(self):
        """a cell of the hills with the level's batches in it is drawn deeper by
        the projection's last term alone (n64_horizon.h HORIZON_BEHIND): at every
        place it is behind the level's own corner, by what the push is worth there"""
        hills = (RENDERER.parent / "n64_horizon.h").read_text(encoding="latin-1")
        behind, least = (float(re.search(rf"^#define {name} ([\d.]+)f$", hills, re.M)[1])
                         for name in ("HORIZON_BEHIND", "HORIZON_LEAST"))
        self.assertIn("projection.m[3][2] /= 1.f + HORIZON_BEHIND / horizon_from();", hills)
        numbers = random.Random(5)
        for part in 1.0, 0.5:
            pushed = self.ours[0], self.ours[1] / (1 + behind / least)
            for _ in range(1000):
                eye = [numbers.uniform(-150, 150) * UNIT, numbers.uniform(-150, 150) * UNIT, numbers.uniform(-10, 10) * UNIT]
                ahead, right, up, matrix = camera(eye, numbers.uniform(0, 6.3), numbers.uniform(-1, 1))
                distance, aside, above = numbers.uniform(least, 150) * UNIT, numbers.uniform(-.6, .6), numbers.uniform(-.4, .4)
                point = [round(eye[k] + distance * (ahead[k] + aside * right[k] + above * up[k])) for k in range(3)]
                level = screen_depth(*corner(matrix, point, self.ours, part), part)[0]
                hill = screen_depth(*corner(matrix, point, pushed, part), part)[0]
                # (the depth's steps that the push is worth there)
                worth = (pushed[1] - self.ours[1]) / distance * 0.5 * STEPS
                self.assertGreater(worth, 0.1)
                self.assertAlmostEqual((hill - level) / worth, 1, delta=0.01)

    def test_every_view_of_the_world_has_it(self):
        """the world's views, and the far objects' smaller space"""
        self.assertRegex(self.source, r"depth_from_w\(viewport, view->z_near \* WORLD_SCALE\);\n\tfit_projection\(viewport, view\);\n\tt3d_viewport_attach")
        self.assertRegex(self.source, r"renderer\.z_far \* scale\);\n\t\tdepth_from_w\(&long_viewport, renderer\.z_near \* scale\);")

    def test_a_trail_still_ends_where_the_level_does(self):
        """without a fog too: the far plane of the depth is no limit any more"""
        ribbon = (RENDERER.parent / "n64_sniper_ribbon.h").read_text(encoding="latin-1")
        struct = re.search(r"struct n64_particle_view\n\{.*?\n\};\n",
                           (RENDERER.parent / "n64.h").read_text(encoding="latin-1"), re.S)[0]
        call = """
#include <stdio.h>
int main(void)
{
	struct n64_particle_view v = {.forward = {1.f}, .right = {0.f, -1.f}, .up = {0.f, 0.f, 1.f},
		.pixels_per_unit = 228.f, .x_scale = 1.f, .x1 = 320.f, .y1 = 240.f, .center_x = 160.f, .center_y = 120.f,
		.z_near = .0625f, .z_far = 1.0e6f, .z_most = 200.f, .z_least = .125f};
	const float lines[3][2] = {{250.f, 300.f}, {150.f, 300.f}, {50.f, 100.f}};
	for (int fog = 0; fog < 2; fog++)
		for (int i = 0; i < 3; i++)
		{
			float start[3] = {lines[i][0], 0.f, 0.f}, end[3] = {lines[i][1], 40.f, 0.f}, out[N64_SNIPER_CLIP][6], least = 1.f;
			v.fog_end = fog ? 90.f : 0.f;
			int count = sniper_ribbon_geometry(&v, start, end, .02f, out, 0);
			for (int k = 0; k < count; k++)
				least = out[k][5] < least ? out[k][5] : least;
			printf("%.1f ", count ? 1.f / least : 0.f);
		}
}
"""
        with tempfile.TemporaryDirectory() as folder:
            for limit, far in (("z_most", ["0.0", "200.0", "100.0"]), ("z_far", ["300.0", "300.0", "100.0"])):
                path = Path(folder, limit + ".c")
                path.write_text(struct + ribbon.replace("view->z_most", "view->" + limit) + call)
                subprocess.run([CC, "-std=gnu11", "-w", "-o", str(path.with_suffix("")), str(path), "-lm"], check=True)
                said = subprocess.run([path.with_suffix("")], check=True, capture_output=True, text=True).stdout.split()
                self.assertEqual(said, far + ["0.0", "0.0", "90.0"], limit)
        self.assertIn("view->z_most = first_person ? 16.f : renderer.z_far;", self.source)
        for name in ("n64_projectiles.c", "n64_projectiles_full.c"):
            text = (RENDERER.parent / name).read_text(encoding="latin-1")
            self.assertRegex(text, r"far = view->fog_end .*? \? view->fog_end : view->z_most;")


if __name__ == "__main__":
    unittest.main()
