"""An object that moves inside its clusters keeps its references (source/structures/cluster_partitions.c): each cluster's list and
each object's clusters are those of an object that is taken out and put back. The game's own functions, cut from the source, with
random clusters in place of the level's. Needs a C compiler."""
import os, re, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
DATA = ("datum_new", "datum_delete", "code_00108cc0")
LISTS = ("reference_list_get_next_datum_index", "reference_list_add")
PARTITIONS = ("code_00180fa0", "reference_list_remove", "cluster_partition_get_next_datum", "cluster_partition_get_first_cluster",
    "cluster_partition_get_next_cluster", "n64_cluster_partition_reconnect_in_place", "cluster_partition_reconnect",
    "cluster_partition_disconnect", "n64_cluster_partition_refresh", "n64_cluster_partition_move", "cluster_partition_get_first_datum")

PRELUDE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_N64 1
#define NONE (-1)
#define TRUE 1
#define __inline static
#define FALSE 0
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof(*(a))))
#define match_assert(file, line, condition)
#define match_vassert(file, line, condition, text)
#define error(...) (missed++)
#define data_verify(data)
#define csmemset memset
typedef unsigned char boolean, byte;
typedef unsigned short word;
typedef struct { float x, y, z; } real_point3d;
struct location { int leaf_index; short cluster_index; };
struct data_array { char name[32]; short maximum_count, size; boolean valid, identifier_zero_invalid; short first_free_absolute_index, count, actual_count, next_identifier; void *data; };
struct datum_header { short identifier; };
struct data_reference { short identifier; word pad; int datum_index, next_reference_index; };
struct cluster_partition { int *cluster_first_data_references; struct data_array *data_reference_data, *cluster_reference_data; };
enum { CLUSTERS = 9, OBJECTS = 40 };
static int missed, changes[2], kept, moved;
/* the clusters that the object is in now */
static short now[CLUSTERS + 60], now_count;
static short structure_clusters_in_sphere(short cluster, real_point3d const *center, float radius, short maximum, short *clusters)
{
	(void)cluster; (void)center; (void)radius;
	memcpy(clusters, now, sizeof(short) * (now_count < maximum ? now_count : maximum));
	return now_count;
}
static void *datum_get(struct data_array *data, int index) { return (char *)data->data + data->size * (short)index; }
static struct data_array pools[2][2];
static int firsts[2][CLUSTERS];
static struct cluster_partition partitions[2] = {{firsts[0], &pools[0][0], &pools[0][1]}, {firsts[1], &pools[1][0], &pools[1][1]}};
static void n64_cluster_partition_changed(struct cluster_partition const *partition, int datum_index) { (void)datum_index; changes[partition - partitions]++; }
"""

MAIN = r"""
static unsigned seed = 7;
static unsigned roll(unsigned n) { seed = seed * 1103515245u + 12345u; return (seed >> 8) % n; }
int main(void)
{
	static struct data_reference room[2][2][600];
	static short clusters[OBJECTS][CLUSTERS], count[OBJECTS];
	int first[2][OBJECTS], i, k, side, step, bad = 0;
	real_point3d center = {0};
	struct location location = {0, 0};

	for (side = 0; side < 2; side++)
		for (k = 0; k < 2; k++)
		{
			struct data_array *pool = &pools[side][k];

			pool->maximum_count = POOL; pool->size = sizeof(struct data_reference); pool->data = room[side][k]; pool->next_identifier = (short)0x8000; pool->valid = TRUE;
		}
	memset(firsts, NONE, sizeof(firsts)); memset(first, NONE, sizeof(first));
	for (step = 0; step < 200000; step++)
	{
		int what = roll(10);

		i = roll(OBJECTS);
		if (!count[i]) what = 0;
		if (what < 4)
		{
			/* other clusters, or the same ones in another order */
			if (what < 3)
			{
				count[i] = 0;
				for (k = 0; k < CLUSTERS; k++) if (roll(3) == 0) clusters[i][count[i]++] = k;
			}
			for (k = 0; k < count[i]; k++) { int j = roll(count[i]); short t = clusters[i][k]; clusters[i][k] = clusters[i][j]; clusters[i][j] = t; }
			moved++;
		}
		now_count = count[i];
		memcpy(now, clusters[i], sizeof(clusters[i]));
		k = changes[0];
		if (what == 9 && !missed)
		{
			/* (it stands still) */
			n64_cluster_partition_refresh(&partitions[0], i, first[0][i]);
		}
		else
		{
			n64_cluster_partition_move(&partitions[0], i, &first[0][i], &center, 1.f, &location);
			/* (whoever keeps a list of near objects asks whether this has moved) */
			if (changes[0] == k) bad++;
			kept += changes[0] == k + 1;
		}
		cluster_partition_disconnect(&partitions[1], i, &first[1][i]);
		cluster_partition_reconnect(&partitions[1], i, &first[1][i], &center, 1.f, &location);
		for (k = 0; k < CLUSTERS; k++)
		{
			int a, b, x = cluster_partition_get_first_datum(&partitions[0], &a, k), y = cluster_partition_get_first_datum(&partitions[1], &b, k);

			for (; x == y && x != NONE; x = cluster_partition_get_next_datum(&partitions[0], &a), y = cluster_partition_get_next_datum(&partitions[1], &b)) {}
			bad += x != y;
		}
		{
			int a, b, x = cluster_partition_get_first_cluster(&partitions[0], &a, first[0][i]), y = cluster_partition_get_first_cluster(&partitions[1], &b, first[1][i]);

			for (; x == y && x != NONE; x = cluster_partition_get_next_cluster(&partitions[0], &a), y = cluster_partition_get_next_cluster(&partitions[1], &b)) {}
			bad += x != y;
		}
		for (k = 0; k < 2; k++) bad += pools[0][k].actual_count != pools[1][k].actual_count;
		if (bad > 20) break;
	}
	printf("%d %d %d %d\n", bad, kept, moved, missed);
	return 0;
}
"""


def functions(path, names):
    text = (ROOT / path).read_text(encoding="latin-1").replace("\r\n", "\n").replace("static __inline__ __attribute__((always_inline)) ", "static ")
    found = {name: re.search(r"\n(?:__inline |static )*[a-z_0-9]+(?: [a-z_0-9]+)* \*?" + name + r"\([^;{]*?\)\n\{.*?\n\}\n", text, re.S)[0] for name in names}
    return "".join(found[name] for name in names)


@unittest.skipUnless(COMPILER, "no C compiler")
class ClusterPartitionTests(unittest.TestCase):
    def run_lists(self, pool=600, change=None):
        """change: (text of the functions, what stands there instead)"""
        code = "".join(functions(path, names) for path, names in (
            ("source/memory/data.c", DATA[::-1]), ("source/objects/data_reference.h", ("n64_reference_list_next",)),
            ("source/objects/reference_lists.h", LISTS), ("source/structures/cluster_partitions.c", PARTITIONS)))
        if change:
            self.assertEqual(code.count(change[0]), 1, change[0])
            code = code.replace(*change)
        code = re.sub(r"\blong\b", "int", code)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "lists.c").write_text(f"#define POOL {pool}\n" + PRELUDE + code + MAIN, encoding="utf-8")
            subprocess.run([COMPILER, "-std=gnu11", "-O1", "-w", "-fno-strict-aliasing", "-o", str(path / "lists"), str(path / "lists.c")], check=True)
            bad, kept, moved, missed = map(int, subprocess.run([str(path / "lists")], check=True, capture_output=True, text=True, timeout=60).stdout.split())
        if not change:
            self.assertGreater(kept, 50000)
            self.assertGreater(moved, 50000)
            self.assertEqual(missed > 1000, pool < 300)
        return bad

    def test_the_lists_are_those_of_an_object_put_back(self):
        self.assertEqual(self.run_lists(), 0)

    def test_a_pool_that_is_full(self):
        # some clusters are left out, for both alike
        self.assertEqual(self.run_lists(pool=100), 0)

    def test_a_fault_is_found(self):
        for change in (("cluster_count == 0 || cluster_indices[--cluster_count] != cluster_index", "cluster_count == 0 || (--cluster_count, FALSE)"),
                       ("	if (cluster_count != 0)\n		return FALSE;\n", ""),
                       ("					long const moved_index = *reference_index;\n", "					break;\n					long const moved_index = *reference_index;\n")):
            with self.subTest(change[0]):
                self.assertGreater(self.run_lists(change=change), 0)


if __name__ == "__main__":
    unittest.main()
