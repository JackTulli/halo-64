/*
N64_BODY_SMOOTH.C

Bodies drawn between their poses (draw only).

The N64 works out a body's pose -- its nodes' matrices -- less often than
Halo, which does it every tick: a bot's every second tick with 4 to 6 bots
and every third with 7 or 8, less often far away, and with three or four
views everybody's every other tick (objects.c n64_far_ai_biped). With four
bots or more a bot also moves every other tick, twice as far (bipeds.c
n64_biped_step). A pose holds places in the world, so a body stood still
until its next pose and then went two or three ticks' way at once, while
the view and its own place in the game went on.

A kept pose is drawn moved by the way the body went since the pose was
made, and turned as far as the body turned: about where Halo, which poses
it every tick, has it then. What it holds, carries and has stuck in it
moves with it, and so do the arrows over it.

The legs of a body that is near go on as they went from the pose before to
this one, and the foot that stands stays on its place on the ground: moved
with the body alone, it would slip forward and jump back with the next pose.
A leg's three joints are moved, its two bones turned to join them.

The game's state is not changed: hits, aim help and what counts as seen
use the pose that is kept, as before. The renderer puts the motion as one
matrix under all of the body's nodes (n64_render.c flush_draws), so that
none of them is worked out again for it. A way that no eye can see, under
half a pixel, is not drawn, and a body in no view gets no note.
n64_vehicle_smooth.c, which does the same for vehicles between their
physics steps, asks here for a body that rides nothing.
*/

#include "cseries.h"

#include "camera/observer.h"
#include "game/game.h"
#include "game/players.h"
#include "objects/objects.h"
#include "objects/object_definitions.h"
#include "models/model_definitions.h"
#include "tag_files/tag_groups.h"
#include "units/units.h"
#include "units/bipeds.h"

#include "../src/n64.h"
#include "n64_body_smooth.h"

#include <math.h>
#include <string.h>

/* (bipeds.c) */
extern int n64_biped_movement_held(long biped_index);
/* (n64_render_game.c) */
boolean n64_object_recently_seen(long object_index);

/* distances are for a view of one radian and 320 pixels, twice as much in a
quarter of the screen: a way of half a pixel there is a body's, as is a turn
of so much at its shoulder */
#define WAY_SEEN 0.0016f
#define TURN_SEEN 0.0052f
/* the legs go on by themselves for a body that walks (this way, or more) so
near that what it saves a foot which stands, .04 a tick, is a pixel; and
from poses so many ticks apart at most (7 or 8 bots: 3) */
#define LEGS_REACH 12.f
#define LEGS_WAY 0.02f
#define LEGS_TICKS 3
/* how much of a leg's way is taken on */
#define LEGS_PART 0.75f
/* the lower foot stands, or is about to, when its ankle is no higher over the
body's place than this (.066 on level ground), the body goes no farther than
this, and one of the feet goes by itself so much of the body's way at least
(none does where the body slides or is pushed) */
#define STAND_HIGH 0.09f
#define STAND_REACH 0.25f
#define STAND_WALKS 0.15f
/* what was seen of a body on a tick counts for so many ticks after it */
#define SEEN_TICKS 4
/* a note is another body's to take so many ticks after its body's last pose,
which says nothing any more then */
#define NOTE_TICKS 16

/* the bodies noted, by their absolute indices (NONE: a free note) */
static short owners[N64_BODY_POSES];

/* each one's last pose */
static struct body_pose
{
	long object_index;
	/* where and when it was made */
	long tick;
	real_point3d position;
	real facing[2];
	/* how far it is behind the body: made on a tick on which the body did
	not move, a tick's way */
	real behind[3];
	/* this frame, if it is drawn moved: how far from its pose, and its turn
	(cosine, sine) */
	real move[3], turn[2];
	/* the last tick on which it was drawn moved, and on which it was so near
	that its legs go on */
	long moved, near;
	/* the legs' joints in the pose before it, from the body's place then
	(1/4096 unit), and the ticks between the two; 0: not known */
	short joints[N64_LEG_NODES][3];
	short ticks;
} poses[N64_BODY_POSES];

/* the bodies drawn moved in this frame, and their notes */
static struct
{
	long body[N64_BODY_POSES];
	signed char note[N64_BODY_POSES];
	int count;
} moving;

/* the motion built last */
static struct
{
	int number;
	long tick;
	struct n64_motion motion;
	struct n64_leg_motion legs;
} built;

/* the kind of body whose legs' joints built.legs has (looked up once a kind):
hip, knee and ankle of the left leg, then of the right; the first -1: it has
not all of them, or another node hangs on them (an Elite's horselink, between
knee and ankle), which would stay where they go on */
static long legs_definition_index = NONE;

/* a body's note, or NULL */
static struct body_pose *pose_of(
	long object_index)
{
	short slot = (short)DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	int i;

	for (i = 0; i < N64_BODY_POSES; i++)
		if (owners[i] == slot)
			return poses[i].object_index == object_index ? &poses[i] : NULL;
	return NULL;
}

static signed char const *leg_nodes_of(
	long definition_index)
{
	static char const *const names[N64_LEG_NODES] =
		{"bip01 l thigh", "bip01 l calf", "bip01 l foot", "bip01 r thigh", "bip01 r calf", "bip01 r foot"};
	struct n64_leg_motion *legs = &built.legs;

	if (legs_definition_index != definition_index)
	{
		long model_index = object_definition_get(definition_index)->object.model.index;
		struct model *model = model_index == NONE ? NULL : model_definition_get(model_index);
		int i, n, found = 0;

		legs_definition_index = definition_index;
		legs->nodes[0] = legs->nodes[1] = 0;
		for (n = 0; model && n < model->nodes.count && n < 64; n++)
			for (i = 0; i < N64_LEG_NODES; i++)
				if (!strcmp(TAG_BLOCK_GET_ELEMENT(&model->nodes, n, struct model_node)->name, names[i]))
				{
					legs->node[i] = (signed char)n;
					legs->nodes[n >> 5] |= 1UL << (n & 31);
					found++;
				}
		for (n = 0; model && n < model->nodes.count && n < 64; n++)
		{
			i = TAG_BLOCK_GET_ELEMENT(&model->nodes, n, struct model_node)->parent_node_index;
			if (i >= 0 && i < 64 && (legs->nodes[i >> 5] & (1UL << (i & 31))) && !(legs->nodes[n >> 5] & (1UL << (n & 31))))
				found = 0;
		}
		if (found != N64_LEG_NODES)
			legs->node[0] = -1;
	}
	return legs->node[0] < 0 ? NULL : legs->node;
}

void n64_body_smooth_new_map(
	void)
{
	int i;

	for (i = 0; i < N64_BODY_POSES; i++)
		owners[i] = NONE;
	moving.count = 0;
	built.number = 0;
	legs_definition_index = NONE;
}

/* a new note for a body: a free one, or one whose body is posed no more;
NULL: none is left, and it is drawn as posed */
static struct body_pose *new_pose(
	long object_index)
{
	short slot = (short)DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	long now = game_time_get();
	struct body_pose *pose;
	int i, found = -1;

	for (i = 0; i < N64_BODY_POSES && (found < 0 || owners[found] != slot); i++)
		if (owners[i] == slot || (found < 0 && (owners[i] == NONE || (unsigned long)(now - poses[i].tick) > NOTE_TICKS)))
			found = i;
	if (found < 0)
		return NULL;
	owners[found] = slot;
	pose = &poses[found];
	pose->object_index = object_index;
	pose->tick = now;
	pose->moved = pose->near = now - SEEN_TICKS - 1;
	pose->ticks = 0;
	return pose;
}

/* (objects.c object_compute_node_matrices, before it: a body's pose is made
now; its matrices are still the last ones) */
void n64_body_pose_made(
	long object_index,
	struct object_datum const *object,
	real_matrix4x3 const *nodes)
{
	struct body_pose *pose;
	long now = game_time_get(), ticks;
	int held, i, k;

	/* (in no view: a note that it has ends at its next frame) */
	if (!n64_object_recently_seen(object_index))
		return;
	pose = pose_of(object_index);
	if (object->object.parent_object_index != NONE)
	{
		/* (in a vehicle) */
		if (pose)
			owners[pose - poses] = NONE;
		return;
	}
	if (!pose && !(pose = new_pose(object_index)))
		return;
	/* (made again in its tick: the pose before stays) */
	if ((ticks = now - pose->tick) != 0)
	{
		signed char const *legs;

		pose->tick = now;
		pose->ticks = 0;
		if ((unsigned long)(now - pose->near) <= SEEN_TICKS && (unsigned long)ticks <= LEGS_TICKS && (legs = leg_nodes_of(object->definition_index)) != NULL)
		{
			for (i = 0; i < N64_LEG_NODES; i++)
				for (k = 0; k < 3; k++)
					pose->joints[i][k] = (short)(((&nodes[legs[i]].position.x)[k] - (&pose->position.x)[k]) * 4096.f);
			pose->ticks = (short)ticks;
		}
	}
	held = n64_biped_movement_held(object_index);
	for (k = 0; k < 3; k++)
		pose->behind[k] = held ? (&object->object.translational_velocity.i)[k] : 0.f;
	pose->position = object->object.position;
	pose->facing[0] = object->object.forward.i;
	pose->facing[1] = object->object.forward.j;
}

/* the body's way since its pose: to where the game has it, and on by its
velocity where it did not move on the last tick; 0: it was put elsewhere (a
teleporter), and is drawn as posed until its next pose */
static int pose_way(
	struct body_pose const *pose,
	struct object_datum const *object,
	real *way)
{
	real const *velocity = &object->object.translational_velocity.i;
	real ticks = (real)(game_time_get() - pose->tick);
	int held = n64_biped_movement_held(pose->object_index), k;
	real length = 0.f, most = 0.f;

	for (k = 0; k < 3; k++)
	{
		way[k] = (&object->object.position.x)[k] - (&pose->position.x)[k] + (held ? velocity[k] : 0.f);
		length += way[k] * way[k];
		most += velocity[k] * velocity[k];
	}
	if (length <= 0.25f + 4.f * most * ticks * ticks)
		return 1;
	way[0] = way[1] = way[2] = 0.f;
	return 0;
}

/* a body's distance from the nearest eye (WAY_SEEN); squared */
static real nearest_eye(
	real_point3d const *position)
{
	real nearest = 1e9f;
	int i, count = local_player_count();

	for (i = 0; i < count; i++)
	{
		struct observer_result const *camera = observer_get_camera((short)i);
		real x = position->x - camera->position.x, y = position->y - camera->position.y, z = position->z - camera->position.z;
		real distance = (x * x + y * y + z * z) * camera->field_of_view * camera->field_of_view;

		if (distance < nearest)
			nearest = distance;
	}
	return count > 2 ? 4.f * nearest : nearest;
}

/* whether a body is drawn moved in this frame: its way and its turn */
static char pose_moves(
	struct body_pose *pose,
	struct object_datum const *object)
{
	long now = game_time_get();
	real distance, c, s;

	/* (it stands where it was posed) */
	if ((unsigned long)(now - pose->tick) > NOTE_TICKS ||
		(pose->position.x == object->object.position.x && pose->position.y == object->object.position.y &&
		pose->position.z == object->object.position.z && pose->facing[0] == object->object.forward.i &&
		pose->facing[1] == object->object.forward.j && !n64_biped_movement_held(pose->object_index)))
		return 0;
	distance = nearest_eye(&pose->position);
	if (distance < LEGS_REACH * LEGS_REACH)
		pose->near = now;
	pose->turn[0] = 1.f;
	pose->turn[1] = 0.f;
	/* (dead: it gets a new facing and another animation at once) */
	if (!pose_way(pose, object, pose->move) || TEST_FLAG(object->object.damage_flags, _object_dead_bit))
		pose->ticks = 0;
	else
	{
		/* (its turn about the vertical; not one over 60 degrees: a new
		facing) */
		c = pose->facing[0] * object->object.forward.i + pose->facing[1] * object->object.forward.j;
		s = pose->facing[0] * object->object.forward.j - pose->facing[1] * object->object.forward.i;
		if (c > 0.5f && fabsf(c * c + s * s - 1.f) < 0.01f && s * s > 1e-4f && s * s > distance * (TURN_SEEN * TURN_SEEN))
		{
			pose->turn[0] = c;
			pose->turn[1] = s;
		}
	}
	return pose->turn[1] != 0.f || pose->move[0] * pose->move[0] + pose->move[1] * pose->move[1] +
		pose->move[2] * pose->move[2] > distance * (WAY_SEEN * WAY_SEEN);
}

/* (n64_vehicle_smooth.c, once a frame, before its objects are gathered: all
bodies in one go, with the code and the cameras in the caches; most stand
where they were posed, and what they hold then finds that out at once) */
void n64_body_smooth_begin(
	void)
{
	int i;

	moving.count = 0;
	for (i = 0; i < N64_BODY_POSES; i++)
	{
		struct object_datum const *object;

		if (owners[i] == NONE)
			continue;
		object = object_try_and_get(poses[i].object_index);
		/* (gone, or in no view: its next pose is not noted) */
		if (!object || !n64_object_recently_seen(poses[i].object_index))
			owners[i] = NONE;
		else if (object->object.parent_object_index == NONE && pose_moves(&poses[i], object))
		{
			moving.body[moving.count] = poses[i].object_index;
			moving.note[moving.count++] = (signed char)i;
		}
	}
}

int n64_body_smooth_number(
	long object_index)
{
	int i;

	for (i = 0; i < moving.count; i++)
		if (moving.body[i] == object_index)
			return moving.note[i] + 1;
	return 0;
}

/* how far a leg's joint went by itself, beside the body, between the last two
poses */
static real joint_way(
	struct body_pose const *pose,
	int joint,
	real const *at,
	real *way)
{
	int k;

	for (k = 0; k < 3; k++)
		way[k] = at[k] - (&pose->position.x)[k] - (real)pose->joints[joint][k] * (1.f / 4096.f);
	return way[0] * way[0] + way[1] * way[1] + way[2] * way[2];
}

/* the foot that stands, as a joint's number (NONE: neither), and its way in
the pose that keeps it on its place when the body is drawn moved: the place
that it has where the pose is not behind the body */
static int standing_foot(
	struct body_pose const *pose,
	signed char const *nodes_of_legs,
	real const *nodes,
	real part,
	real *stay)
{
	real const *left = nodes + 13 * nodes_of_legs[2] + 10, *right = nodes + 13 * nodes_of_legs[5] + 10;
	real const *at = left[2] < right[2] ? left : right;
	real move[3], way, least, x, y;

	move[0] = pose->move[0] - pose->behind[0];
	move[1] = pose->move[1] - pose->behind[1];
	move[2] = pose->move[2] - pose->behind[2];
	way = move[0] * move[0] + move[1] * move[1] + move[2] * move[2];
	least = STAND_WALKS * STAND_WALKS * way;
	part *= part;
	if (at[2] - pose->position.z > STAND_HIGH || way > STAND_REACH * STAND_REACH ||
		(joint_way(pose, 2, left, stay) * part < least && joint_way(pose, 5, right, stay) * part < least))
		return NONE;
	/* (back by the body's motion since then: its way, then its turn about the
	pivot) */
	x = at[0] - pose->position.x;
	y = at[1] - pose->position.y;
	stay[0] = pose->turn[0] * (x - move[0]) + pose->turn[1] * (y - move[1]) - x;
	stay[1] = pose->turn[0] * (y - move[1]) - pose->turn[1] * (x - move[0]) - y;
	stay[2] = -move[2];
	return at == left ? 2 : 5;
}

/* the legs' own way on, for part of what they did between the last two poses */
static void legs_way(
	struct body_pose const *pose,
	signed char const *nodes_of_legs,
	real const *nodes,
	real part)
{
	real stay[3];
	int stands = standing_foot(pose, nodes_of_legs, nodes, part, stay), i, k;

	part *= LEGS_PART;

	for (i = N64_LEG_NODES - 1; i >= 0; i--)
	{
		real const *at = nodes + 13 * nodes_of_legs[i] + 10;
		real *on = built.legs.on[i], *bend = built.legs.bend[i];
		real d[3], e[3], length;

		joint_way(pose, i, at, on);
		for (k = 0; k < 3; k++)
		{
			on[k] *= part;
			/* (the knee of the leg that stands: halfway with its foot) */
			if (i == stands)
			{
				stay[k] -= on[k];
				on[k] += stay[k];
			}
			else if (i == stands - 1)
				on[k] += 0.5f * stay[k];
		}
		if (i % 3 == 2)
			continue;
		/* (the bone from this joint to the next: its old way d, and how much
		farther its end goes than its start, e) */
		length = 0.f;
		for (k = 0; k < 3; k++)
		{
			d[k] = nodes[13 * nodes_of_legs[i + 1] + 10 + k] - at[k];
			e[k] = built.legs.on[i + 1][k] - on[k];
			length += d[k] * d[k];
		}
		length = length > 1e-6f ? 1.f / length : 0.f;
		bend[0] = (d[1] * e[2] - d[2] * e[1]) * length;
		bend[1] = (d[2] * e[0] - d[0] * e[2]) * length;
		bend[2] = (d[0] * e[1] - d[1] * e[0]) * length;
	}
}

const struct n64_motion *n64_body_smooth_motion(
	int number)
{
	struct body_pose *pose = &poses[number - 1];
	struct n64_motion *motion = &built.motion;
	long now = game_time_get();
	int k;

	if (built.number == number && built.tick == now)
		return motion;
	built.number = number;
	built.tick = now;
	pose->moved = now;
	for (k = 0; k < 3; k++)
	{
		motion->pivot[k] = (&pose->position.x)[k];
		motion->move[k] = pose->move[k];
	}
	motion->turns = 0;
	motion->legs = NULL;
	if (pose->turn[1] != 0.f)
	{
		motion->turns = N64_MOTION_LEVEL;
		motion->turn[0] = motion->turn[4] = pose->turn[0];
		motion->turn[3] = pose->turn[1];
		motion->turn[1] = -pose->turn[1];
		motion->turn[8] = 1.f;
	}
	if (pose->near == now && pose->ticks && now - 1 - pose->tick > 0 && now - 1 - pose->tick <= pose->ticks &&
		motion->move[0] * motion->move[0] + motion->move[1] * motion->move[1] > LEGS_WAY * LEGS_WAY)
	{
		struct biped_datum const *biped = biped_get(pose->object_index);
		signed char const *legs = TEST_FLAG(biped->biped.flags, _biped_airborne_bit) ? NULL :
			leg_nodes_of(biped->definition_index);

		if (legs)
		{
			legs_way(pose, legs, (real const *)((byte const *)biped + biped->object.node_matrices.offset),
				(real)(now - 1 - pose->tick) / (real)pose->ticks);
			motion->legs = &built.legs;
		}
	}
	return motion;
}

int n64_body_smooth_way(
	long object_index,
	float *way)
{
	struct object_datum const *object = object_get(object_index);
	struct body_pose const *pose;

	if (object->object.type != _object_type_biped || object->object.parent_object_index != NONE)
		return 0;
	pose = pose_of(object_index);
	if (!pose || (unsigned long)(game_time_get() - pose->moved) > SEEN_TICKS || !n64_object_recently_seen(object_index))
		return 0;
	pose_way(pose, object, way);
	return 1;
}
