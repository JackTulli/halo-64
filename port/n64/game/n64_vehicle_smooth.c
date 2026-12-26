/*
N64_VEHICLE_SMOOTH.C

Vehicles drawn between their physics steps (draw only).

The N64 works out a vehicle's physics and moves it every other tick (every
fourth with ANIMATIONS HALF RATE: physics.c n64_vehicle_physics_turn), but
the view turns every frame. So a moving vehicle, its riders and, from a
seat, the whole scene stepped at 15 Hz (7.5 Hz) while the view turned
smoothly. On a tick without its step, a vehicle and what rides it are
drawn moved on by its velocity and turned by its angular velocity for the
ticks since its step: about where Halo, which moves it every tick, has it
then. The view of a player who rides it moves with it.

A gunned turret that turns most of the way round (a Warthog's, a
Scorpion's) is drawn on its aim: moved with the hull, not turned with it.
The game turns such a turret to its gunner's aim every tick, so a turret
turned with the hull's extra turn would shake against the gunner's view.
A turret that turns little (a Ghost's guns) points where the hull points
and is turned with it.

The game's state is not changed: the renderer moves each node's matrix as
it converts it (n64.h struct n64_motion, n64_render.c moved_node; a
carried flag's cloth, n64_dynamic.c). No copy of any matrix is kept. A
view still culls by the game's places and eye (n64_render_view_cull_eye),
so it draws the same objects as before, and the game, which counts what
a view draws as seen, counts the same.
*/

#include "cseries.h"

#include "camera/director.h"
#include "game/game.h"
#include "game/players.h"
#include "game/local_players.h"
#include "objects/objects.h"
#include "objects/object_definitions.h"
#include "physics/physics.h"
#include "render/render.h"
#include "models/model_definitions.h"
#include "models/model_animation_definitions.h"
#include "tag_files/tag_groups.h"
#include "units/units.h"
#include "units/unit_definitions.h"

#include "../src/n64.h"
#include "n64_vehicle_smooth.h"
#include "n64_body_smooth.h"

#include <math.h>
#include <string.h>

/* the vehicles drawn moved in a frame: past this many, the rest are drawn
where the game keeps them (as before), with their riders */
#define SMOOTH_VEHICLES 8
/* a turret held on its aim turns over this much yaw (radians: 90 degrees) */
#define HELD_YAW_RANGE 1.5707964f
/* the vehicle kinds whose turret groups are kept */
#define KINDS 4

/* A vehicle kind's turret: the nodes its aim turns -- those its aiming and
looking screens rotate (units.c unit_preprocess_node_orientations) and
every node under them -- in up to N64_MOTION_GROUPS groups, each under its
top turned node (its root). Never the vehicle's root node (the hull). */
static struct turret
{
	long definition_index;
	short aiming, looking;
	int root_count;
	short root[N64_MOTION_GROUPS];
	unsigned long group[N64_MOTION_GROUPS][2];
} turrets[KINDS];
static int turret_next;

/* the frame's moving vehicles between their steps */
static struct smooth_vehicle
{
	long index;
	struct n64_motion motion;
} smooth[SMOOTH_VEHICLES];
static int smooth_count;
static long smooth_frame = -1;

static int node_in(const unsigned long *mask, int node)
{
	return node >= 0 && node < 64 && (mask[node >> 5] & (1UL << (node & 31))) != 0;
}

/* v by the 3x3 matrix r (rows) */
static void turn_by(const real *r, real *v)
{
	real x = v[0], y = v[1], z = v[2];

	v[0] = r[0] * x + r[1] * y + r[2] * z;
	v[1] = r[3] * x + r[4] * y + r[5] * z;
	v[2] = r[6] * x + r[7] * y + r[8] * z;
}

/* point p as the hull is drawn: turned about the pivot, then moved */
static void hull_moved(const struct n64_motion *motion, const real *p, real *out)
{
	real q[3];
	int k;

	for (k = 0; k < 3; k++)
		q[k] = p[k] - motion->pivot[k];
	if (motion->turns)
		turn_by(motion->turn, q);
	for (k = 0; k < 3; k++)
		out[k] = q[k] + motion->pivot[k] + motion->move[k];
}

/* a vehicle kind's turret (looked up once a kind); NULL: none */
static struct turret *turret_of(struct unit_datum *unit)
{
	short aiming = unit->unit.animation.aiming_screen_index, looking = unit->unit.animation.looking_screen_index;
	struct object_definition *definition;
	struct turret *turret;
	struct model *model;
	struct animation_graph *graph;
	unsigned long turned[2] = {0, 0};
	short screens[2];
	int i, n, count;

	for (i = 0; i < KINDS; i++)
	{
		turret = &turrets[i];
		if (turret->definition_index == unit->definition_index && turret->aiming == aiming && turret->looking == looking)
			return turret->root_count ? turret : NULL;
	}
	turret = &turrets[turret_next++ % KINDS];
	memset(turret, 0, sizeof(*turret));
	turret->definition_index = unit->definition_index;
	turret->aiming = aiming;
	turret->looking = looking;
	definition = object_definition_get(unit->definition_index);
	if (definition->object.model.index == NONE || unit->object.animation.animation_graph_index == NONE)
		return NULL;
	model = model_definition_get(definition->object.model.index);
	graph = animation_graph_definition_get(unit->object.animation.animation_graph_index);
	count = model->nodes.count < 64 ? model->nodes.count : 64;
	screens[0] = aiming;
	screens[1] = looking;
	for (i = 0; i < 2; i++)
	{
		if (screens[i] != NONE && screens[i] >= 0 && screens[i] < graph->animations.count)
		{
			struct animation *animation = TAG_BLOCK_GET_ELEMENT(&graph->animations, screens[i], struct animation);

			turned[0] |= animation->nodes_with_rotation_flags[0];
			turned[1] |= animation->nodes_with_rotation_flags[1];
		}
	}
	turned[0] &= ~1UL;
	for (n = 1; n < count; n++)
	{
		int p = n, top = -1, depth = 0, g;

		/* (the node's top turned node, up its parents) */
		while (p >= 0 && p < count && depth++ < 64)
		{
			if (node_in(turned, p))
				top = p;
			p = TAG_BLOCK_GET_ELEMENT(&model->nodes, p, struct model_node)->parent_node_index;
		}
		if (top < 0)
			continue;
		for (g = 0; g < turret->root_count && turret->root[g] != top; g++)
			;
		if (g == turret->root_count)
		{
			/* (more groups than kept: no turret held, as before) */
			if (g == N64_MOTION_GROUPS)
			{
				turret->root_count = 0;
				return NULL;
			}
			turret->root[turret->root_count++] = (short)top;
		}
		turret->group[g][n >> 5] |= 1UL << (n & 31);
	}
	return turret->root_count ? turret : NULL;
}

/* a vehicle's motion this frame; 0: drawn where the game keeps it (at rest,
carried, no physics, or moved on the last tick) */
static int vehicle_motion(long vehicle_index, struct smooth_vehicle *e)
{
	struct unit_datum *vehicle = (struct unit_datum *)object_get(vehicle_index);
	struct n64_motion *motion = &e->motion;
	struct object_definition *definition;
	struct turret *turret;
	real w, a, s, c, u, x, y, z;
	long last = game_time_get() - 1;
	int k, g;

	if (vehicle->object.parent_object_index != NONE || TEST_FLAG(vehicle->object.flags, _object_at_rest_bit))
		return 0;
	definition = object_definition_get(vehicle->definition_index);
	if (definition->object.physics.index == NONE)
		return 0;
	/* (the ticks since its last step: the last tick run is game_time_get() - 1) */
	for (k = 0; k < 4 && !n64_vehicle_sample_ticks(vehicle_index, last - k); k++)
		;
	if (k == 0 || k == 4)
		return 0;
	e->index = vehicle_index;
	/* (it turns about its centre of mass, as physics.c turns it: a physics
	object's position is that centre, objects.c placing its model from it) */
	motion->pivot[0] = vehicle->object.position.x;
	motion->pivot[1] = vehicle->object.position.y;
	motion->pivot[2] = vehicle->object.position.z;
	/* (velocities are per tick) */
	motion->move[0] = vehicle->object.translational_velocity.i * k;
	motion->move[1] = vehicle->object.translational_velocity.j * k;
	motion->move[2] = vehicle->object.translational_velocity.k * k;
	w = sqrtf(vehicle->object.angular_velocity.i * vehicle->object.angular_velocity.i +
		vehicle->object.angular_velocity.j * vehicle->object.angular_velocity.j +
		vehicle->object.angular_velocity.k * vehicle->object.angular_velocity.k);
	/* (the turn as one matrix, Rodrigues' formula; none below a
	ten-thousandth of a radian) */
	a = w * k;
	motion->turns = a > 1e-4f;
	if (motion->turns)
	{
		real *r = motion->turn;

		x = vehicle->object.angular_velocity.i / w;
		y = vehicle->object.angular_velocity.j / w;
		z = vehicle->object.angular_velocity.k / w;
		s = sinf(a);
		c = cosf(a);
		u = 1.f - c;
		r[0] = c + x * x * u; r[1] = x * y * u - z * s; r[2] = x * z * u + y * s;
		r[3] = y * x * u + z * s; r[4] = c + y * y * u; r[5] = y * z * u - x * s;
		r[6] = z * x * u - y * s; r[7] = z * y * u + x * s; r[8] = c + z * z * u;
	}
	/* (a gunned turret that turns most of the way round: each group's root
	moved as the hull is, its nodes not turned) */
	motion->held_count = 0;
	if (vehicle->unit.gunner_object_index != NONE &&
		vehicle->unit.animation.aiming_screen_bounds.x1 - vehicle->unit.animation.aiming_screen_bounds.x0 > HELD_YAW_RANGE &&
		(turret = turret_of(vehicle)) != NULL)
	{
		const real *nodes = (const real *)object_get_node_matrices(vehicle_index);

		for (g = 0; g < turret->root_count; g++)
		{
			const real *p = nodes + 13 * turret->root[g] + 10;
			real moved[3];

			hull_moved(motion, p, moved);
			motion->held_move[g][0] = moved[0] - p[0];
			motion->held_move[g][1] = moved[1] - p[1];
			motion->held_move[g][2] = moved[2] - p[2];
			motion->held_nodes[g][0] = turret->group[g][0];
			motion->held_nodes[g][1] = turret->group[g][1];
		}
		motion->held_count = turret->root_count;
	}
	return 1;
}

static int listed(long vehicle_index)
{
	int i;

	for (i = 0; i < smooth_count; i++)
	{
		if (smooth[i].index == vehicle_index)
			return 1;
	}
	return 0;
}

/* the frame's moving vehicles, and its bodies drawn between their poses, once
a frame (the first view's eye asks first) */
static void smooth_frame_begin(void)
{
	struct object_iterator iterator;
	short local;

	if (smooth_frame == (long)render.frame_index)
		return;
	smooth_frame = (long)render.frame_index;
	smooth_count = 0;
	/* (first the vehicles that carry a local player, whose views ride them,
	then the rest in object order while the list has room) */
	for (local = 0; local < MAXIMUM_LOCAL_PLAYERS && smooth_count < SMOOTH_VEHICLES; local++)
	{
		long player_index = local_player_get_player_index(local), unit_index, vehicle_index;

		if (player_index == NONE || (unit_index = player_get(player_index)->unit_index) == NONE ||
			object_get(unit_index)->object.parent_object_index == NONE)
			continue;
		vehicle_index = object_get_ultimate_parent(unit_index);
		if (object_get(vehicle_index)->object.type == _object_type_vehicle && !listed(vehicle_index) &&
			vehicle_motion(vehicle_index, &smooth[smooth_count]))
			smooth_count++;
	}
	object_iterator_new(&iterator, _object_mask_vehicle, FLAG(_object_header_visible_bit));
	while (smooth_count < SMOOTH_VEHICLES && object_iterator_next(&iterator) != NULL)
	{
		if (!listed(iterator.index) && vehicle_motion(iterator.index, &smooth[smooth_count]))
			smooth_count++;
	}
	n64_body_smooth_begin();
}

static struct smooth_vehicle *smooth_of(long vehicle_index)
{
	int i;

	smooth_frame_begin();
	for (i = 0; i < smooth_count; i++)
	{
		if (smooth[i].index == vehicle_index)
			return &smooth[i];
	}
	return NULL;
}

/* held group g of the vehicle's own node (-1: none) */
static int held_group(const struct n64_motion *motion, int node)
{
	int g;

	for (g = 0; g < motion->held_count; g++)
	{
		if (node_in(motion->held_nodes[g], node))
			return g;
	}
	return -1;
}

void n64_vehicle_smooth_new_map(void)
{
	int i;

	for (i = 0; i < KINDS; i++)
		turrets[i].definition_index = NONE;
	smooth_count = 0;
	smooth_frame = -1;
	n64_body_smooth_new_map();
}

/* a rider's rule (or what it carries): the held group of the vehicle's node
it hangs from, so that it moves with a held turret; else N64_MOTION_RIDER */
static int rider_group(const struct smooth_vehicle *e, long object_index, long ultimate_parent)
{
	long o = object_index, parent;
	int guard = 0, group;

	if (!e->motion.held_count)
		return N64_MOTION_RIDER;
	while ((parent = object_get(o)->object.parent_object_index) != NONE && parent != ultimate_parent && guard++ < 8)
		o = parent;
	if (parent == ultimate_parent && (group = held_group(&e->motion, object_get(o)->object.parent_node_index)) >= 0)
		return group;
	return N64_MOTION_RIDER;
}

void n64_vehicle_smooth_object(long object_index, long ultimate_parent, signed char *motion, signed char *group)
{
	struct smooth_vehicle *e;

	*motion = 0;
	if ((e = smooth_of(ultimate_parent)) == NULL)
	{
		/* (a body between its poses, and what it holds) */
		int body = n64_body_smooth_number(ultimate_parent);

		if (body)
		{
			*motion = (signed char)(SMOOTH_VEHICLES + body);
			*group = (signed char)(object_index == ultimate_parent ? N64_MOTION_VEHICLE : N64_MOTION_RIDER);
		}
		return;
	}
	*motion = (signed char)(e - smooth + 1);
	*group = (signed char)(object_index == ultimate_parent ? N64_MOTION_VEHICLE :
		rider_group(e, object_index, ultimate_parent));
}

const struct n64_motion *n64_vehicle_smooth_motion(int motion)
{
	return motion > SMOOTH_VEHICLES ? n64_body_smooth_motion(motion - SMOOTH_VEHICLES) :
		motion > 0 && motion <= smooth_count ? &smooth[motion - 1].motion : NULL;
}

void n64_vehicle_smooth_point(long object_index, float *point)
{
	struct smooth_vehicle *e;
	long ultimate_parent;
	real p[3];

	if (object_index == NONE)
		return;
	ultimate_parent = object_get_ultimate_parent(object_index);
	e = smooth_of(ultimate_parent);
	p[0] = point[0];
	p[1] = point[1];
	p[2] = point[2];
	if (e == NULL)
	{
		int body = n64_body_smooth_number(ultimate_parent);

		if (body)
			n64_motion_point(n64_body_smooth_motion(body), N64_MOTION_RIDER, p, point);
		return;
	}
	n64_motion_point(&e->motion, object_index == ultimate_parent ? N64_MOTION_RIDER :
		rider_group(e, object_index, ultimate_parent), p, point);
}

void n64_vehicle_smooth_view(short local_player_index, float *position)
{
	long player_index = local_player_get_player_index(local_player_index), unit_index, parent;
	struct smooth_vehicle *e;
	struct object_datum *ridden;
	struct unit_datum *unit;
	real anchor[3], moved[3];
	int group = -1, k;

	smooth_frame_begin();
	if (player_index == NONE)
		return;
	if ((unit_index = player_get(player_index)->unit_index) == NONE)
	{
		/* (a dead player's camera: moved with the body that it looks at,
		where that is drawn moved) */
		extern long n64_director_dead_camera_unit(short local_player_index);
		struct object_datum *seen;

		if ((unit_index = n64_director_dead_camera_unit(local_player_index)) == NONE ||
			(seen = object_try_and_get(unit_index)) == NULL)
			return;
		moved[0] = anchor[0] = seen->object.bounding_sphere_center.x;
		moved[1] = anchor[1] = seen->object.bounding_sphere_center.y;
		moved[2] = anchor[2] = seen->object.bounding_sphere_center.z;
		n64_vehicle_smooth_point(unit_index, moved);
		for (k = 0; k < 3; k++)
			position[k] += moved[k] - anchor[k];
		return;
	}
	if ((parent = object_get(unit_index)->object.parent_object_index) == NONE ||
		(e = smooth_of(object_get_ultimate_parent(unit_index))) == NULL)
		return;
	/* (only a camera that follows the rider: first person, or the following
	camera behind him; not a flying or scripted one) */
	switch (director_get_perspective(local_player_index))
	{
	case _director_perspective_first_person:
	case _director_perspective_third_person:
		break;
	default:
		return;
	}
	/* (the eye's anchor as the game has it -- units.c unit_get_camera_position:
	the seat's camera marker, else the place of what the unit rides -- moved
	as it is drawn: with a held turret if the marker is on one, else with
	the hull) */
	ridden = object_get(parent);
	unit = unit_get(unit_index);
	anchor[0] = ridden->object.position.x;
	anchor[1] = ridden->object.position.y;
	anchor[2] = ridden->object.position.z;
	if (TEST_FLAG(_object_mask_unit, ridden->object.type) && unit->unit.parent_seat_index != NONE)
	{
		struct unit_definition *definition = unit_definition_get(ridden->definition_index);

		if (unit->unit.parent_seat_index >= 0 && unit->unit.parent_seat_index < definition->unit.seats.count)
		{
			struct unit_seat *seat = TAG_BLOCK_GET_ELEMENT(&definition->unit.seats, unit->unit.parent_seat_index,
				struct unit_seat);
			struct object_marker marker;

			if (seat->camera.marker_name[0] && object_get_marker_by_name(parent, seat->camera.marker_name, &marker, 1))
			{
				anchor[0] = marker.matrix.position.x;
				anchor[1] = marker.matrix.position.y;
				anchor[2] = marker.matrix.position.z;
				if (parent == e->index)
					group = held_group(&e->motion, marker.node_index);
			}
		}
	}
	if (group >= 0)
	{
		for (k = 0; k < 3; k++)
			position[k] += e->motion.held_move[group][k];
		return;
	}
	hull_moved(&e->motion, anchor, moved);
	for (k = 0; k < 3; k++)
		position[k] += moved[k] - anchor[k];
}
