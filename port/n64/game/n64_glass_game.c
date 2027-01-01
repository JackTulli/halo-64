/*
N64_GLASS_GAME.C

The glass's module (port/n64/src/n64_glass.h), the half that asks the game:
what the pieces of a broken pane (n64_glass_pieces.c) follow.
*/

#include "cseries.h"

#include "game/game.h"
#include "math/real_math.h"
#include "physics/collisions.h"

#include "../src/n64.h"

long n64_glass_time(void)
{
	return game_time_get();
}

/* (as Halo's particles ask, source/physics/point_physics.c) */
float n64_glass_way(const float from[3], const float step[3])
{
	struct collision_result hit;

	return collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit),
		(const real_point3d *)from, (const real_vector3d *)step, NONE, &hit) ? hit.t : 1.f;
}
