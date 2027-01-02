/*
COLLISION_FEATURES.C
*/

/* ---------- headers */

#include "cseries.h"
#include "collision_features.h"
#include "collision_bsp.h"
#include "collision_bsp_definitions.h"
#include "collision_models.h"
#ifdef HALO_N64
#include "collisions.h"
#endif
#include "render/render_debug.h"
#include "tag_files/tag_groups.h"

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

/* ---------- prototypes */

/* ---------- globals */

#ifdef HALO_N64
/* (on the N64: one feature list for all, collision_features.h) */
struct collision_feature_list collision_shared_features;
static boolean collision_shared_features_busy = FALSE;
struct n64_feature_reach n64_feature_reach;
#endif

/* ---------- public code */

#ifdef HALO_N64
struct collision_feature_list *n64_shared_features_take(
	void)
{
	extern void n64_fatal(char const *text);

	if (collision_shared_features_busy)
		n64_fatal("the list of collision features was asked for while it is in use");
	collision_shared_features_busy = TRUE;

	return &collision_shared_features;
}

void n64_shared_features_give(
	void)
{
	collision_shared_features_busy = FALSE;

	return;
}
#endif

#ifdef HALO_N64
/* Which features a pill's move cannot reach (n64_feature_reach). The move stays
within a distance of its start, and a feature is left out only where the feature's
own test (collision_sphere_test_vector and the others below) says no from every
place there, by far more than its rounding: the list's hits are the same, in the
same order. A feature left out is counted, so that the list is full at the same
one (N64_FEATURE_ROOM).

A line's rounding grows with its length: some room more for that, and a line
longer than N64_LONG_LINE stays. */
#define N64_LONG_LINE 512.f
#define N64_LINE_ROOM (1.f/1024.f)

#define N64_FEATURE_ROOM(features, type) \
	((features)->count[type] + n64_feature_reach.left_out[type] < MAXIMUM_COLLISION_FEATURES_PER_TEST)

static boolean n64_feature_sphere_left_out(
	real x,
	real y,
	real z,
	real radius)
{
	real distance = n64_feature_reach.distance;

	if (distance != 0.f)
	{
		x -= n64_feature_reach.point.x;
		y -= n64_feature_reach.point.y;
		z -= n64_feature_reach.point.z;
		distance += radius;
		if (x*x + y*y + z*z > distance*distance)
		{
			n64_feature_reach.left_out[_collision_feature_sphere]++;
			return TRUE;
		}
	}

	return FALSE;
}

/* (by the box around the line: every place of the move is farther from the line
than its width) */
static boolean n64_line_out_of_reach(
	real x,
	real y,
	real z,
	real_vector3d const *vector,
	real width)
{
	real x1;
	real y1;
	real z1;
	real size;
	real distance;

	x -= n64_feature_reach.point.x;
	y -= n64_feature_reach.point.y;
	z -= n64_feature_reach.point.z;
	x1 = x + vector->i;
	y1 = y + vector->j;
	z1 = z + vector->k;
	size = fabsf(x) + fabsf(y) + fabsf(z) + fabsf(x1) + fabsf(y1) + fabsf(z1);
	distance = size*N64_LINE_ROOM + width + n64_feature_reach.distance;

	return size < N64_LONG_LINE &&
		((x > distance && x1 > distance) || (x < -distance && x1 < -distance) ||
			(y > distance && y1 > distance) || (y < -distance && y1 < -distance) ||
			(z > distance && z1 > distance) || (z < -distance && z1 < -distance));
}

static boolean n64_feature_cylinder_left_out(
	real x,
	real y,
	real z,
	real_vector3d const *vector,
	real width)
{
	if (n64_feature_reach.distance != 0.f && n64_line_out_of_reach(x, y, z, vector, width))
	{
		n64_feature_reach.left_out[_collision_feature_cylinder]++;
		return TRUE;
	}

	return FALSE;
}

/* distance: from the prism's plane to the move's start */
static boolean n64_prism_out_of_reach(
	real distance,
	real width)
{
	real reach = n64_feature_reach.distance;

	return reach != 0.f && (distance > width + reach || distance < -reach);
}

static boolean n64_feature_prism_left_out(
	real distance,
	real width)
{
	if (n64_prism_out_of_reach(distance, width))
	{
		n64_feature_reach.left_out[_collision_feature_prism]++;
		return TRUE;
	}

	return FALSE;
}

#define N64_SPHERE_LEFT_OUT n64_feature_sphere_left_out
#define N64_CYLINDER_LEFT_OUT n64_feature_cylinder_left_out
#define N64_PRISM_MADE n64_feature_prism_made

/* the list's last prism goes when the whole move is outside one of its sides */
static void n64_feature_prism_made(
	struct collision_feature_list *features,
	struct collision_prism const *prism)
{
	real reach = n64_feature_reach.distance;

	if (reach != 0.f)
	{
		real_point3d on_plane;
		real_point2d point;
		real_point2d const *point0 = &prism->points[prism->point_count - 1];
		real_point2d const *point1 = prism->points;
		short point_index;

		point_from_line3d(
			&n64_feature_reach.point,
			&prism->plane.n,
			-plane3d_distance_to_point(&prism->plane, &n64_feature_reach.point),
			&on_plane);
		project_point3d(&on_plane, prism->projection_axis, prism->projection_sign, &point);
		for (point_index = 0; point_index < prism->point_count; point_index++)
		{
			real i = point1->x - point0->x;
			real j = point1->y - point0->y;

			if (i*(point.y - point0->y) - j*(point.x - point0->x) < -((fabsf(i) + fabsf(j))*reach))
			{
				features->count[_collision_feature_prism]--;
				n64_feature_reach.left_out[_collision_feature_prism]++;
				return;
			}
			point0 = point1++;
		}
	}

	return;
}

/* TRUE when all that collision_features_from_point makes is out of reach */
boolean n64_vertex_out_of_reach(
	real_point3d const *point,
	real height,
	real width)
{
	real_vector3d vector;

	vector.i = 0.f;
	vector.j = 0.f;
	vector.k = height;

	return n64_line_out_of_reach(point->x, point->y, point->z - height, &vector, width);
}

/* TRUE when all that collision_features_from_line makes is out of reach (above
or below a steep line the prisms' sides meet at a sharp point, where their test
says less clearly no) */
boolean n64_edge_out_of_reach(
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width)
{
	real x = point->x - n64_feature_reach.point.x;
	real y = point->y - n64_feature_reach.point.y;
	real z = point->z - n64_feature_reach.point.z;
	real x1 = x + vector->i;
	real y1 = y + vector->j;
	real z1 = z + vector->k;
	real size = fabsf(x) + fabsf(y) + fabsf(z) + fabsf(x1) + fabsf(y1) + fabsf(z1);
	real distance = size*N64_LINE_ROOM + width + n64_feature_reach.distance;

	if (!(size < N64_LONG_LINE))
		return FALSE;
	if ((x > distance && x1 > distance) || (x < -distance && x1 < -distance) ||
		(y > distance && y1 > distance) || (y < -distance && y1 < -distance))
	{
		return TRUE;
	}

	return (fabsf(vector->i) + fabsf(vector->j))*16.f > fabsf(vector->k) &&
		((z - height > distance && z1 - height > distance) || (z < -distance && z1 < -distance));
}
#else
#define N64_FEATURE_ROOM(features, type) \
	((features)->count[type] < MAXIMUM_COLLISION_FEATURES_PER_TEST)
#define N64_SPHERE_LEFT_OUT(x, y, z, radius) FALSE
#define N64_CYLINDER_LEFT_OUT(x, y, z, vector, width) FALSE
#define N64_PRISM_MADE(features, prism)
#endif

void collision_features_new(
	struct collision_feature_list *features)
{
	memset(features->count, 0, sizeof(features->count));
	return;
}

void collision_features_from_point(
	real_point3d const *point,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features)
{
	if (N64_FEATURE_ROOM(features, _collision_feature_sphere) &&
		!N64_SPHERE_LEFT_OUT(point->x, point->y, point->z, width))
	{
		struct collision_sphere *sphere = &features->spheres[features->count[_collision_feature_sphere]++];
		sphere->object_index = object_index;
		sphere->surface_index = surface_index;
		sphere->flags = flags;
		sphere->breakable_surface_index = breakable_surface_index;
		sphere->material_index = material_index;
		sphere->center = *point;
		sphere->radius = width;
	}

	if (height > 0.0f)
	{
		real new_height = point->z - height;
		real_vector3d up;

		set_real_vector3d(&up, 0.0f, 0.0f, height);
		if (N64_FEATURE_ROOM(features, _collision_feature_sphere) &&
			!N64_SPHERE_LEFT_OUT(point->x, point->y, new_height, width))
		{
			struct collision_sphere *sphere = &features->spheres[features->count[_collision_feature_sphere]++];
			sphere->object_index = object_index;
			sphere->surface_index = surface_index;
			sphere->flags = flags;
			sphere->breakable_surface_index = breakable_surface_index;
			sphere->material_index = material_index;
			set_real_point3d(&sphere->center, point->x, point->y, new_height);
			sphere->radius = width;
		}

		if (N64_FEATURE_ROOM(features, _collision_feature_cylinder) &&
			!N64_CYLINDER_LEFT_OUT(point->x, point->y, new_height, &up, width))
		{
			struct collision_cylinder *cylinder = &features->cylinders[features->count[_collision_feature_cylinder]++];
			cylinder->object_index = object_index;
			cylinder->surface_index = surface_index;
			cylinder->flags = flags;
			cylinder->breakable_surface_index = breakable_surface_index;
			cylinder->material_index = material_index;
			set_real_point3d(&cylinder->base, point->x, point->y, new_height);
			cylinder->height = up;
			cylinder->width = width;
		}
	}

	return;
}

void collision_features_from_line(
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features)
{
	real_vector2d n;

	if (N64_FEATURE_ROOM(features, _collision_feature_cylinder) &&
		!N64_CYLINDER_LEFT_OUT(point->x, point->y, point->z, vector, width))
	{
		struct collision_cylinder *cylinder = &features->cylinders[features->count[_collision_feature_cylinder]++];
		cylinder->object_index = object_index;
		cylinder->surface_index = surface_index;
		cylinder->flags = flags;
		cylinder->breakable_surface_index = breakable_surface_index;
		cylinder->material_index = material_index;
		cylinder->base = *point;
		cylinder->height = *vector;
		cylinder->width = width;
	}

	if (height > 0.0f)
	{
		if (N64_FEATURE_ROOM(features, _collision_feature_cylinder) &&
			!N64_CYLINDER_LEFT_OUT(point->x, point->y, point->z - height, vector, width))
		{
			struct collision_cylinder *cylinder = &features->cylinders[features->count[_collision_feature_cylinder]++];
			cylinder->object_index = object_index;
			cylinder->surface_index = surface_index;
			cylinder->flags = flags;
			cylinder->breakable_surface_index = breakable_surface_index;
			cylinder->material_index = material_index;
			set_real_point3d(&cylinder->base, point->x, point->y, point->z - height);
			cylinder->height = *vector;
			cylinder->width = width;
		}

		perpendicular2d((real_vector2d const *)vector, &n);

		if (normalize2d(&n) != 0.0f)
		{
			real plane_distance = dot_product2d((real_vector2d const *)point, &n);
			short point_index;
			real_point3d points[4];
			boolean front = TRUE;
#ifdef HALO_N64
			boolean back = TRUE;

			if (n64_feature_reach.distance != 0.f)
			{
				real distance = dot_product2d((real_vector2d const *)&n64_feature_reach.point, &n) - plane_distance;

				/* (each is counted in its turn below: the list may be full
				between the two) */
				front = !n64_prism_out_of_reach(distance, width);
				back = !n64_prism_out_of_reach(-distance, width);
				if (!front && !back)
				{
					n64_feature_reach.left_out[_collision_feature_prism] += 2;
					return;
				}
			}
#endif
			points[0] = *point;
			add_vectors3d((real_vector3d const *)point, vector, (real_vector3d *)&points[1]);
			points[2] = points[1];
			points[2].z -= height;
			points[3] = *point;
			points[3].z -= height;

			if (front && N64_FEATURE_ROOM(features, _collision_feature_prism))
			{
				struct collision_prism *prism = &features->prisms[features->count[_collision_feature_prism]++];
				prism->object_index = object_index;
				prism->surface_index = surface_index;
				prism->flags = flags;
				prism->breakable_surface_index = breakable_surface_index;
				prism->material_index = material_index;
				set_real_vector3d(&prism->plane.n, n.i, n.j, 0.0f);
				prism->plane.d = plane_distance;
				prism->height = width;
				prism->projection_axis = projection_from_vector3d(&prism->plane.n);
				prism->projection_sign = projection_sign_from_vector3d(&prism->plane.n, prism->projection_axis);
				prism->point_count = NUMBER_OF_VERTICES_PER_QUADRILATERAL;
				for (point_index = 0; point_index < prism->point_count; point_index++)
				{
					project_point3d(&points[point_index], prism->projection_axis, prism->projection_sign, &prism->points[point_index]);
				}
				N64_PRISM_MADE(features, prism);
			}
#ifdef HALO_N64
			if (!front)
				n64_feature_reach.left_out[_collision_feature_prism]++;
			if (!back)
			{
				n64_feature_reach.left_out[_collision_feature_prism]++;
				return;
			}
#endif

			{
				real_point3d temp = points[1];
				points[1] = points[3];
				points[3] = temp;
			}

			if (N64_FEATURE_ROOM(features, _collision_feature_prism))
			{
				struct collision_prism *prism = &features->prisms[features->count[_collision_feature_prism]++];
				prism->object_index = object_index;
				prism->surface_index = surface_index;
				prism->flags = flags;
				prism->breakable_surface_index = breakable_surface_index;
				prism->material_index = material_index;
				set_real_vector3d(&prism->plane.n, -n.i, -n.j, 0.0f);
				prism->plane.d = -plane_distance;
				prism->height = width;
				prism->projection_axis = projection_from_vector3d(&prism->plane.n);
				prism->projection_sign = projection_sign_from_vector3d(&prism->plane.n, prism->projection_axis);
				prism->point_count = NUMBER_OF_VERTICES_PER_QUADRILATERAL;
				for (point_index = 0; point_index < prism->point_count; point_index++)
				{
					project_point3d(&points[point_index], prism->projection_axis, prism->projection_sign, &prism->points[point_index]);
				}
				N64_PRISM_MADE(features, prism);
			}
		}
	}

	return;
}

void collision_features_from_polygon(
	short point_count,
	real_point3d const *points,
	real_plane3d const *plane,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features)
{
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 241, point_count<=MAXIMUM_POINTS_PER_COLLISION_PRISM);

	if (N64_FEATURE_ROOM(features, _collision_feature_prism))
	{
		struct collision_prism *prism = &features->prisms[features->count[_collision_feature_prism]++];
		short point_index;

		prism->object_index = object_index;
		prism->surface_index = surface_index;
		prism->flags = flags;
		prism->breakable_surface_index = breakable_surface_index;
		prism->material_index = material_index;
		prism->plane = *plane;
		prism->height = width;
		prism->projection_axis = projection_from_vector3d(&prism->plane.n);
		prism->projection_sign = projection_sign_from_vector3d(&prism->plane.n, prism->projection_axis);
		prism->point_count = point_count;

		for (point_index = 0; point_index < prism->point_count; point_index++)
		{
			project_point3d(&points[point_index], prism->projection_axis, prism->projection_sign, &prism->points[point_index]);
		}

		if (height > 0.0f && plane->n.k < 0.0f)
		{
			prism->plane.d -= height * prism->plane.n.k;
			if (prism->projection_axis != _z)
			{
				short component = global_projection3d_mappings[prism->projection_axis][prism->projection_sign][1] == _z;
				match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 283, global_projection3d_mappings[prism->projection_axis][prism->projection_sign][component]==_z);
				for (point_index = 0; point_index < prism->point_count; point_index++)
				{
					prism->points[point_index].n[component] -= height;
				}
			}
		}
		N64_PRISM_MADE(features, prism);
	}

	return;
}

void collision_features_from_vertex(
	struct collision_bsp const *bsp,
	long vertex_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features)
{
	struct collision_vertex const *vertex;
	struct collision_edge const *edge;
	struct collision_surface const *surface;
	real_point3d point;
	real_point3d const *feature_point;
	long surface_index;

	vertex = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, vertex_index, struct collision_vertex);
	edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, vertex->first_edge_index, struct collision_edge);
	surface = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[0], struct collision_surface);
	surface_index = object_index != NONE ? NONE : edge->surface_indices[0];

	if (matrix)
	{
		feature_point = matrix4x3_transform_point(matrix, &vertex->point, &point);
	}
	else
	{
		feature_point = &vertex->point;
	}

	collision_features_from_point(
		feature_point,
		height,
		width,
		object_index,
		surface_index,
		surface->flags,
		surface->breakable_surface_index,
		surface->material_index,
		features);

	return;
}

void collision_features_from_edge(
	struct collision_bsp const *bsp,
	long edge_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features)
{
	struct collision_edge const *edge;
	struct collision_surface const *surface0;
	struct collision_surface const *surface1;
	struct collision_vertex const *vertex0;
	struct collision_vertex const *vertex1;
	real_plane3d const *plane0;
	real_plane3d const *plane1;
	real_point3d point;
	real_point3d const *feature_point;
	real_vector3d vector;
	real_vector3d const *feature_vector;
	boolean plane0_negated;
	boolean plane1_negated;
	boolean valid_edge;
	long plane0_index;
	long plane1_index;
	long surface_index;

	edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, edge_index, struct collision_edge);
	surface0 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[0], struct collision_surface);
	surface1 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[1], struct collision_surface);

	if (surface0->plane_designator != surface1->plane_designator)
	{
		vertex0 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[0], struct collision_vertex);
		vertex1 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[1], struct collision_vertex);
		plane0_index = surface0->plane_designator & LONG_MAX;
		plane1_index = surface1->plane_designator & LONG_MAX;
		plane0 = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, plane0_index, real_plane3d);
		plane1 = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, plane1_index, real_plane3d);
		plane0_negated = (surface0->plane_designator & LONG_MIN) != 0;
		plane1_negated = (surface1->plane_designator & LONG_MIN) != 0;
		vector_from_points3d(&vertex0->point, &vertex1->point, &vector);

		if (plane0_index == plane1_index)
		{
			valid_edge = TRUE;
		}
		else if (plane0_negated == plane1_negated)
		{
			valid_edge = triple_product3d(&plane0->n, &plane1->n, &vector) > -_real_epsilon;
		}
		else
		{
			valid_edge = triple_product3d(&plane0->n, &plane1->n, &vector) < _real_epsilon;
		}

		if (valid_edge)
		{
			surface_index = object_index == NONE ? edge->surface_indices[0] : NONE;

			if (matrix)
			{
				feature_vector = matrix4x3_transform_vector(matrix, &vector, &vector);
			}
			else
			{
				feature_vector = &vector;
			}

			if (matrix)
			{
				feature_point = matrix4x3_transform_point(matrix, &vertex0->point, &point);
			}
			else
			{
				feature_point = &vertex0->point;
			}

			collision_features_from_line(
				feature_point,
				feature_vector,
				height,
				width,
				object_index,
				surface_index,
				surface0->flags,
				surface0->breakable_surface_index,
				surface0->material_index,
				features);
		}
	}

	return;
}

void collision_features_from_surface(
	struct collision_bsp const *bsp,
	long surface_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features)
{
	struct collision_surface const *surface;
	real_plane3d plane;
	real_point3d points[MAXIMUM_VERTICES_PER_COLLISION_SURFACE];
	short point_count;
	short point_index;
	long feature_surface_index;

	surface = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, surface_index, struct collision_surface);
	bsp3d_get_plane_from_designator(&bsp->bsp3d, surface->plane_designator, &plane);
	if (matrix)
	{
		matrix4x3_transform_plane(matrix, &plane, &plane);
	}
#ifdef HALO_N64
	/* (the prism's plane, as collision_features_from_polygon moves it: the
	corners of a surface out of reach aren't looked up) */
	if (n64_feature_reach.distance != 0.f)
	{
		real distance = plane3d_distance_to_point(&plane, &n64_feature_reach.point);

		if (height > 0.0f && plane.n.k < 0.0f)
		{
			distance += height * plane.n.k;
		}
		if (n64_feature_prism_left_out(distance, width))
			return;
	}
#endif
	point_count = collision_surface_polygon(bsp, surface_index, points);
	if (matrix)
	{
		for (point_index = 0; point_index < point_count; point_index++)
		{
			matrix4x3_transform_point(matrix, &points[point_index], &points[point_index]);
		}
	}

	feature_surface_index = object_index != NONE ? NONE : surface_index;
	collision_features_from_polygon(
		point_count,
		points,
		&plane,
		height,
		width,
		object_index,
		feature_surface_index,
		surface->flags,
		surface->breakable_surface_index,
		surface->material_index,
		features);

	return;
}

#ifdef HALO_N64
/* ---------- the features of a biped's list (collisions.c, n64_pill_cache)

The level's lines and surfaces around a biped stay the same for some moves, and so
does most of what their features are made of. The first move that reaches a piece
makes that part once (n64_kept_line_make, n64_kept_surface_make: the code of
collision_features_from_edge, _line, _surface and _polygon), and each move adds the
features from it: the same ones, left out or counted by the same tests, in the same
order. The pill's height and width are not in it, so it holds while the biped
crouches too. */

/* FALSE: the line has no features */
boolean n64_kept_line_make(
	struct collision_bsp const *bsp,
	long edge_index,
	struct n64_kept_line *line)
{
	struct collision_edge const *edge;
	struct collision_surface const *surface0;
	struct collision_surface const *surface1;
	struct collision_vertex const *vertex0;
	struct collision_vertex const *vertex1;
	real_plane3d const *plane0;
	real_plane3d const *plane1;
	real_vector3d vector;
	long plane0_index;
	long plane1_index;

	edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, edge_index, struct collision_edge);
	surface0 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[0], struct collision_surface);
	surface1 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[1], struct collision_surface);
	if (surface0->plane_designator == surface1->plane_designator)
		return FALSE;
	vertex0 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[0], struct collision_vertex);
	vertex1 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[1], struct collision_vertex);
	plane0_index = surface0->plane_designator & LONG_MAX;
	plane1_index = surface1->plane_designator & LONG_MAX;
	vector_from_points3d(&vertex0->point, &vertex1->point, &vector);
	if (plane0_index != plane1_index)
	{
		real product;

		plane0 = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, plane0_index, real_plane3d);
		plane1 = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, plane1_index, real_plane3d);
		product = triple_product3d(&plane0->n, &plane1->n, &vector);
		if ((surface0->plane_designator ^ surface1->plane_designator) & LONG_MIN ?
			!(product < _real_epsilon) :
			!(product > -_real_epsilon))
		{
			return FALSE;
		}
	}

	line->surface_index = edge->surface_indices[0];
	line->flags = surface0->flags;
	line->breakable_surface_index = surface0->breakable_surface_index;
	line->material_index = surface0->material_index;
	perpendicular2d((real_vector2d const *)&vector, &line->normal);
	line->sides = normalize2d(&line->normal) != 0.0f;
	if (line->sides)
	{
		real_vector3d normal;

		line->distance = dot_product2d((real_vector2d const *)&vertex0->point, &line->normal);
		set_real_vector3d(&normal, line->normal.i, line->normal.j, 0.0f);
		line->projection_axis = (byte)projection_from_vector3d(&normal);
		line->projection_sign = (byte)projection_sign_from_vector3d(&normal, line->projection_axis);
	}

	return TRUE;
}

void n64_kept_surface_make(
	struct collision_bsp const *bsp,
	long surface_index,
	struct n64_kept_surface *kept)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, surface_index, struct collision_surface);
	real_point3d points[MAXIMUM_VERTICES_PER_COLLISION_SURFACE];
	short projection_axis;
	boolean projection_sign;
	short point_index;

	bsp3d_get_plane_from_designator(&bsp->bsp3d, surface->plane_designator, &kept->plane);
	kept->surface_index = (short)surface_index;
	kept->flags = surface->flags;
	kept->breakable_surface_index = surface->breakable_surface_index;
	kept->material_index = surface->material_index;
	projection_axis = projection_from_vector3d(&kept->plane.n);
	projection_sign = projection_sign_from_vector3d(&kept->plane.n, projection_axis);
	kept->projection = (byte)(projection_axis * 2 + projection_sign);
	kept->point_count = (byte)collision_surface_polygon(bsp, surface_index, points);
	for (point_index = 0; point_index < kept->point_count; point_index++)
		project_point3d(&points[point_index], projection_axis, projection_sign, &kept->points[point_index]);

	return;
}

static void n64_kept_line_prism(
	struct n64_kept_line const *line,
	boolean back,
	real_point3d const *points,
	real width,
	struct collision_feature_list *features)
{
	struct collision_prism *prism = &features->prisms[features->count[_collision_feature_prism]++];
	short projection_axis = line->projection_axis;
	boolean projection_sign = back ? !line->projection_sign : line->projection_sign;
	short point_index;

	prism->object_index = NONE;
	prism->surface_index = line->surface_index;
	prism->flags = line->flags;
	prism->breakable_surface_index = line->breakable_surface_index;
	prism->material_index = line->material_index;
	prism->plane.n.i = back ? -line->normal.i : line->normal.i;
	prism->plane.n.j = back ? -line->normal.j : line->normal.j;
	prism->plane.n.k = 0.0f;
	prism->plane.d = back ? -line->distance : line->distance;
	prism->height = width;
	prism->projection_axis = projection_axis;
	prism->projection_sign = projection_sign;
	prism->point_count = NUMBER_OF_VERTICES_PER_QUADRILATERAL;
	for (point_index = 0; point_index < NUMBER_OF_VERTICES_PER_QUADRILATERAL; point_index++)
	{
		/* (the back one goes around the other way: 0, 3, 2, 1) */
		project_point3d(
			&points[back ? (4 - point_index) & 3 : point_index],
			projection_axis,
			projection_sign,
			&prism->points[point_index]);
	}
	n64_feature_prism_made(features, prism);

	return;
}

/* point, vector: the edge's own, as the list's test has them */
void n64_features_from_kept_line(
	struct n64_kept_line const *line,
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width,
	struct collision_feature_list *features)
{
	real_point3d points[NUMBER_OF_VERTICES_PER_QUADRILATERAL];
	real base_z = point->z;
	boolean front = TRUE;
	boolean back = TRUE;
	short which;

	for (which = 0; which < 2; which++)
	{
		if (N64_FEATURE_ROOM(features, _collision_feature_cylinder) &&
			!n64_feature_cylinder_left_out(point->x, point->y, base_z, vector, width))
		{
			struct collision_cylinder *cylinder = &features->cylinders[features->count[_collision_feature_cylinder]++];

			cylinder->object_index = NONE;
			cylinder->surface_index = line->surface_index;
			cylinder->flags = line->flags;
			cylinder->breakable_surface_index = line->breakable_surface_index;
			cylinder->material_index = line->material_index;
			set_real_point3d(&cylinder->base, point->x, point->y, base_z);
			cylinder->height = *vector;
			cylinder->width = width;
		}
		if (!(height > 0.0f))
			return;
		base_z = point->z - height;
	}
	if (!line->sides)
		return;

	if (n64_feature_reach.distance != 0.f)
	{
		real distance = dot_product2d((real_vector2d const *)&n64_feature_reach.point, &line->normal) - line->distance;

		front = !n64_prism_out_of_reach(distance, width);
		back = !n64_prism_out_of_reach(-distance, width);
		if (!front && !back)
		{
			n64_feature_reach.left_out[_collision_feature_prism] += 2;
			return;
		}
	}
	points[0] = *point;
	add_vectors3d((real_vector3d const *)point, vector, (real_vector3d *)&points[1]);
	points[2] = points[1];
	points[2].z -= height;
	points[3] = *point;
	points[3].z -= height;
	/* (each is counted in its turn: the list may be full between the two) */
	if (!front)
		n64_feature_reach.left_out[_collision_feature_prism]++;
	else if (N64_FEATURE_ROOM(features, _collision_feature_prism))
		n64_kept_line_prism(line, FALSE, points, width, features);
	if (!back)
		n64_feature_reach.left_out[_collision_feature_prism]++;
	else if (N64_FEATURE_ROOM(features, _collision_feature_prism))
		n64_kept_line_prism(line, TRUE, points, width, features);

	return;
}

void n64_features_from_kept_surface(
	struct n64_kept_surface const *kept,
	real height,
	real width,
	struct collision_feature_list *features)
{
	boolean lowered = height > 0.0f && kept->plane.n.k < 0.0f;

	if (n64_feature_reach.distance != 0.f)
	{
		real distance = plane3d_distance_to_point(&kept->plane, &n64_feature_reach.point);

		if (lowered)
			distance += height * kept->plane.n.k;
		if (n64_feature_prism_left_out(distance, width))
			return;
	}
	if (N64_FEATURE_ROOM(features, _collision_feature_prism))
	{
		struct collision_prism *prism = &features->prisms[features->count[_collision_feature_prism]++];
		short point_index;

		prism->object_index = NONE;
		prism->surface_index = kept->surface_index;
		prism->flags = kept->flags;
		prism->breakable_surface_index = kept->breakable_surface_index;
		prism->material_index = kept->material_index;
		prism->plane = kept->plane;
		prism->height = width;
		prism->projection_axis = kept->projection >> 1;
		prism->projection_sign = kept->projection & 1;
		prism->point_count = kept->point_count;
		for (point_index = 0; point_index < kept->point_count; point_index++)
			prism->points[point_index] = kept->points[point_index];
		if (lowered)
		{
			prism->plane.d -= height * prism->plane.n.k;
			if (prism->projection_axis != _z)
			{
				short component = global_projection3d_mappings[prism->projection_axis][prism->projection_sign][1] == _z;

				for (point_index = 0; point_index < kept->point_count; point_index++)
					prism->points[point_index].n[component] -= height;
			}
		}
		n64_feature_prism_made(features, prism);
	}

	return;
}

/* collision_fix_pill asks of up to 18 points whether anything blocks each: a
feature of its list that holds the point, or collision_test_point. Beside a
vehicle the list has up to 768 features, 43 KB, and a body that leaves a vehicle
asks at up to 27 places from the seat and 27 more around the vehicle.

Here no list is made. The walk that made it (collision_get_features_in_sphere)
notes the BSPs that the place's sphere may reach, in its order, and a BSP is
looked at when a point is still open after those before it (n64_place_more):
its pieces -- vertices, edges and surfaces -- are kept for the points asked about
later. A feature is a piece grown by the pill, so it holds a point only if the
pill standing there touches the piece: that is asked first, in the BSP's own
space. Where the answer is clear by far more than the rounding of the tests it
stands; else the piece's features are made and tested, by the very tests of the
list. The list held the first 256 of each type: once there may be more, the
pieces' features are counted (n64_place_count). */
enum
{
	N64_FEW_PLACE_POINTS = 4,
	/* (in a place's pieces: how many of a BSP follow, and which one it is) */
	N64_PLACE_COUNT_SHIFT = 16,
	/* (a piece there: the type in the two top bits, how many of its features
	the list has room for, two bits for each type, and the index) */
	N64_PLACE_PIECE_BITS = 22,
	N64_PLACE_PIECE_INDEX = (1 << N64_PLACE_PIECE_BITS) - 1,
	/* (two spheres and a cylinder; two cylinders and two prisms; a prism) */
	N64_VERTEX_FEATURES = 0x06,
	N64_EDGE_FEATURES = 0x28,
	N64_SURFACE_FEATURES = 0x10,
};

struct n64_pill_place *n64_pill_place;

/* how near the outside of a piece's features the pieces' own tests decide: far
more than the rounding of either (about 0.0001 at most); the same along a
piece, where short sides make more of it */
#define N64_PLACE_SLOP 0.00390625f
#define N64_PLACE_SIDE_SLOP 0.015625f
/* (a model's corner in the world is where it is in the model but for 1/1024, a
few times the rounding there: a short edge may point elsewhere. The square of
twice that) */
#define N64_PLACE_TURN (1.0f / (512.0f * 512.0f))

/* the points or the ray that a place's pieces are held against */
struct n64_place_sieve
{
	struct n64_place_point *points; /* (a ray: the lower end or the middle of its way, as far as it goes) */
	short point_count;
	short far_count; /* the first ones are far from the BSP looked at */
	boolean points_only; /* no ray */
	real rise; /* a ray down: how far up from there it begins */
	real reach; /* a ray back: how far around there it goes */

	/* in the space of the BSP looked at */
	struct collision_bsp const *bsp;
	boolean level;
	boolean sure; /* points that a piece is sure to hold are taken out at once */
	real_vector3d up;
	real width; /* the pill's, the reach and the slop */
	real inner_width; /* the pill's without the slop */
	real under; /* the reach and the slop */
	real height; /* the pill's */
	real top; /* the pill's and the rise */
	real around; /* from the middle of the pill to all of it */
	real around_squared;
	real local_rise;
};

/* the piece's features, alone in the list */
static void n64_place_make_features(
	struct n64_pill_place const *place,
	struct n64_place_bsp const *here,
	unsigned long type,
	long index)
{
	struct collision_feature_list *features = place->features;

	/* (collision_features_new, here: with one more call the compiler makes a
	function of it, and physics_compute_unit_collisions grows by 1 KB) */
	features->count[_collision_feature_sphere] = 0;
	features->count[_collision_feature_cylinder] = 0;
	features->count[_collision_feature_prism] = 0;
	if (!here->bsp)
	{
		real_point3d base;
		real height;
		real width;

		biped_get_physics_pill(here->object_index, &base, &height, &width);
		base.z += height;
		collision_features_from_point(&base, height + place->height, width + place->width,
			here->object_index, NONE, 0, (byte)NONE, NONE, features);
	}
	else
	{
		(type == _collision_feature_sphere ? collision_features_from_vertex :
			type == _collision_feature_cylinder ? collision_features_from_edge :
			collision_features_from_surface)(
			here->bsp, index, here->matrix, place->height, place->width, here->object_index, features);
	}

	return;
}

/* Which features an edge has (collision_features_from_edge): none (0) if its
surfaces do not stick out there, two cylinders (1), and two prisms (2) unless it
is upright. */
static unsigned long n64_place_edge_features(
	struct n64_pill_place const *place,
	struct n64_place_bsp const *here,
	long edge_index)
{
	struct collision_bsp const *bsp = here->bsp;
	struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, edge_index, struct collision_edge);
	long designator0 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[0], struct collision_surface)->plane_designator;
	long designator1 = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, edge->surface_indices[1], struct collision_surface)->plane_designator;
	real_vector3d vector;
	real length_squared;
	real rise;
	real limit;

	if (designator0 == designator1)
		return 0;
	vector_from_points3d(
		&TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[0], struct collision_vertex)->point,
		&TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[1], struct collision_vertex)->point,
		&vector);
	if ((designator0 ^ designator1) & LONG_MAX)
	{
		real product = triple_product3d(
			&TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, designator0 & LONG_MAX, real_plane3d)->n,
			&TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, designator1 & LONG_MAX, real_plane3d)->n,
			&vector);

		if (!((designator0 ^ designator1) & LONG_MIN ? product < _real_epsilon : product > -_real_epsilon))
			return 0;
	}

	/* (nearly upright: as its features say. The squares of a long edge lose more
	to rounding) */
	rise = dot_product3d(&vector, &here->inverse.up);
	limit = here->inverse.scale * 0.001953125f;
	length_squared = magnitude_squared3d(&vector);
	if (length_squared - rise * rise > limit * limit + 0.00001f * length_squared)
		return 2;
	n64_place_make_features(place, here, _collision_feature_cylinder, edge_index);

	return place->features->count[_collision_feature_prism] ? 2 : 1;
}

/* The next of the BSP's pieces that the pill at one of the points may touch, or
the end. (Where the list has room for all features of a piece, the points that
they are sure to hold are taken out at once. No point left: the end.) */
static unsigned long const *n64_points_next_near_piece(
	struct n64_pill_place const *place,
	struct n64_place_bsp const *here,
	struct n64_place_sieve *sieve,
	unsigned long const *word,
	unsigned long const *word_end)
{
	struct collision_bsp const *bsp = sieve->bsp;
	struct n64_place_point *first = sieve->points + sieve->far_count;
	struct n64_place_point *end = sieve->points + sieve->point_count;
	boolean near = FALSE;
	real up_i = sieve->up.i;
	real up_j = sieve->up.j;
	real up_k = sieve->up.k;
	real width = sieve->width;
	real width_squared = width * width;
	real inner_squared = sieve->inner_width * sieve->inner_width;
	real height = sieve->height;
	real top = sieve->top;
	real around_squared = sieve->around_squared;

	for (; word < word_end && first < end; word++)
	{
		unsigned long const type = *word >> 30;
		long const index = *word & N64_PLACE_PIECE_INDEX;
		unsigned long const features = *word >> N64_PLACE_PIECE_BITS & 0x3F;
		struct n64_place_point *point = first;

		if (type == _collision_feature_sphere)
		{
			struct collision_vertex const *vertex = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, index, struct collision_vertex);
			real x = vertex->point.x;
			real y = vertex->point.y;
			real z = vertex->point.z;

			while (point < end)
			{
				real i = x - point->middle.x;
				real j = y - point->middle.y;
				real k = z - point->middle.z;
				real rise;
				real distance_squared;

				if (i * i + j * j + k * k > around_squared)
				{
					point++;
					continue;
				}
				i = x - point->local.x;
				j = y - point->local.y;
				k = z - point->local.z;
				rise = i * up_i + j * up_j + k * up_k;
				distance_squared = i * i + j * j + k * k - rise * rise;
				/* (above the pill, or below it) */
				if (rise > top)
					rise -= top;
				else if (rise > 0.0f)
					rise = 0.0f;
				distance_squared += rise * rise;
				if (distance_squared < inner_squared && features == N64_VERTEX_FEATURES && sieve->sure)
				{
					*point = *--end;
					continue;
				}
				near |= distance_squared <= width_squared;
				point++;
			}
		}
		else if (type == _collision_feature_cylinder)
		{
			struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, index, struct collision_edge);
			struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[0], struct collision_vertex);
			struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[1], struct collision_vertex);
			real x = vertex0->point.x;
			real y = vertex0->point.y;
			real z = vertex0->point.z;
			real edge_i = vertex1->point.x - x;
			real edge_j = vertex1->point.y - y;
			real edge_k = vertex1->point.z - z;
			real edge_rise = edge_i * up_i + edge_j * up_j + edge_k * up_k;
			real lowest = (edge_rise < 0.0f ? edge_rise : 0.0f) - width - top;
			real highest = (edge_rise > 0.0f ? edge_rise : 0.0f) + width;
			/* (the edge's length seen from above; its square and the points' lose
			more to rounding the longer it is) */
			real edge_squared = edge_i * edge_i + edge_j * edge_j + edge_k * edge_k;
			real length_squared = edge_squared - edge_rise * edge_rise;
			real reach_squared = width_squared + 0.000002f * edge_squared;
			/* (no less than the square of half the edge and the pill's half) */
			real far_squared = edge_squared * 0.5f + around_squared * 2.0f;
			real middle_x = x + edge_i * 0.5f;
			real middle_y = y + edge_j * 0.5f;
			real middle_z = z + edge_k * 0.5f;

			boolean whole = sieve->sure && features == N64_EDGE_FEATURES &&
				length_squared >= 0.00390625f && edge_rise * edge_rise <= length_squared * 16.0f;
			short has = NONE;

			while (point < end)
			{
				real i = point->middle.x - middle_x;
				real j = point->middle.y - middle_y;
				real k = point->middle.z - middle_z;
				real rise;

				if (i * i + j * j + k * k > far_squared)
				{
					point++;
					continue;
				}
				i = point->local.x - x;
				j = point->local.y - y;
				k = point->local.z - z;
				rise = i * up_i + j * up_j + k * up_k;
				if (rise >= lowest && rise <= highest)
				{
					real along = i * edge_i + j * edge_j + k * edge_k - rise * edge_rise;
					real distance_squared = i * i + j * j + k * k - rise * rise;

					boolean close;
					boolean sure = FALSE;

					if (along <= 0.0f || along >= length_squared)
					{
						if (along > 0.0f)
							distance_squared += length_squared - along - along;
						close = distance_squared <= reach_squared;
					}
					else
					{
						real across = distance_squared * length_squared - along * along;

						close = across <= reach_squared * length_squared + 0.0000001f;
						if (whole && across < inner_squared * length_squared)
						{
							real side = N64_PLACE_SIDE_SLOP * N64_PLACE_SIDE_SLOP * length_squared;
							real other = length_squared - along;

							/* (between its ends, and the pill from below it to
							above it there) */
							rise = edge_rise * along - rise * length_squared;
							sure = along * along > side && other * other > side &&
								rise > N64_PLACE_SIDE_SLOP * length_squared &&
								rise < (height - N64_PLACE_SIDE_SLOP) * length_squared;
						}
					}
					if (close)
					{
						if (has == NONE)
							has = n64_place_edge_features(place, here, index);
						if (!has)
							break;
						if (sure && has == 2)
						{
							*point = *--end;
							continue;
						}
						near = TRUE;
					}
				}
				point++;
			}
		}
		else
		{
			struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, index, struct collision_surface);
			long plane_designator = surface->plane_designator;
			real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, plane_designator & LONG_MAX, real_plane3d);
			real normal_i = plane->n.i;
			real normal_j = plane->n.j;
			real normal_k = plane->n.k;
			real plane_d = plane->d;
			real under = sieve->under;
			real local_rise = sieve->local_rise;
			real way_squared = local_rise * local_rise + under * under;
			real normal_up;
			real rise;
			real highest;
			real lowest;

			if (plane_designator & LONG_MIN)
			{
				normal_i = -normal_i;
				normal_j = -normal_j;
				normal_k = -normal_k;
				plane_d = -plane_d;
			}
			normal_up = normal_i * up_i + normal_j * up_j + normal_k * up_k;
			/* (one that faces down is met by the pill's top) */
			rise = normal_up < 0.0f ? height : 0.0f;
			plane_d -= rise * normal_up;
			lowest = -under;
			highest = width;
			if (normal_up < 0.0f)
				highest -= local_rise * normal_up;
			else
				lowest -= local_rise * normal_up;
			for (; point < end; point++)
			{
				real distance = point->local.x * normal_i + point->local.y * normal_j + point->local.z * normal_k - plane_d;

				if (distance >= lowest && distance <= highest)
				{
					real x = point->local.x + rise * up_i;
					real y = point->local.y + rise * up_j;
					real z = point->local.z + rise * up_k;
					boolean sure = features == N64_SURFACE_FEATURES && sieve->sure && distance > N64_PLACE_SLOP &&
						distance < sieve->inner_width;
					long edge_index = surface->first_edge_index;

					/* (a model's plane that stands may be met by either end) */
					if (!sieve->level && normal_up > -0.0001f && normal_up < 0.0001f)
					{
						near = TRUE;
						break;
					}
					do
					{
						struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, edge_index, struct collision_edge);
						boolean reverse = edge->surface_indices[1] == index;
						struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[reverse], struct collision_vertex);
						struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[!reverse], struct collision_vertex);
						real edge_i = vertex1->point.x - vertex0->point.x;
						real edge_j = vertex1->point.y - vertex0->point.y;
						real edge_k = vertex1->point.z - vertex0->point.z;
						real i = x - vertex0->point.x;
						real j = y - vertex0->point.y;
						real k = z - vertex0->point.z;
						real inside = (edge_j * k - edge_k * j) * normal_i + (edge_k * i - edge_i * k) * normal_j +
							(edge_i * j - edge_j * i) * normal_k;
						real length_squared = edge_i * edge_i + edge_j * edge_j + edge_k * edge_k;

						if (local_rise > 0.0f)
						{
							/* (the most on a ray's way down) */
							real higher = local_rise * ((edge_j * up_k - edge_k * up_j) * normal_i +
								(edge_k * up_i - edge_i * up_k) * normal_j + (edge_i * up_j - edge_j * up_i) * normal_k);

							if (higher > 0.0f)
								inside += higher;
						}
						if (inside < 0.0f ?
							inside * inside > 2.0f * under * under * length_squared + N64_PLACE_TURN * (i * i + j * j + k * k + way_squared) :
							inside * inside < N64_PLACE_SIDE_SLOP * N64_PLACE_SIDE_SLOP * length_squared + 0.000004f)
						{
							sure = FALSE;
							if (inside < 0.0f)
								break;
						}
						else if (inside < 0.0f)
						{
							sure = FALSE;
						}
						edge_index = edge->edge_indices[reverse];
					}
					while (edge_index != surface->first_edge_index);
					if (edge_index == surface->first_edge_index)
					{
						if (sure)
							*point-- = *--end;
						else
							near = TRUE;
					}
				}
			}
		}
		if (near)
			break;
	}
	sieve->point_count = end - sieve->points;

	return first < end ? word : word_end;
}

/* takes out the points that the piece's features hold (the last open point takes
a blocked one's place) */
static void n64_points_ask_features(
	struct n64_place_sieve *sieve,
	struct collision_feature_list const *features)
{
	struct n64_place_point *open = sieve->points + sieve->far_count;
	struct collision_plane collision;

	while (open < sieve->points + sieve->point_count)
	{
		if (collision_features_test_point(features, &open->point, &collision))
			*open = sieve->points[--sieve->point_count];
		else
			open++;
	}

	return;
}

/* the ray against the piece's features: the closest hit, as
collision_features_test_vector finds it going through a list type by type (of two
as close, the first of the lower type) */
static void n64_ray_ask_features(
	struct n64_place_ray *ray,
	struct collision_feature_list *features)
{
	short counts[NUMBER_OF_COLLISION_FEATURE_TYPES];
	short feature_type;

	for (feature_type = 0; feature_type < NUMBER_OF_COLLISION_FEATURE_TYPES; feature_type++)
	{
		counts[feature_type] = features->count[feature_type];
		features->count[feature_type] = 0;
	}
	for (feature_type = 0; feature_type < NUMBER_OF_COLLISION_FEATURE_TYPES; feature_type++)
	{
		struct collision_plane collision;

		if (!counts[feature_type])
			continue;
		features->count[feature_type] = counts[feature_type];
		if (collision_features_test_vector(features, &ray->point, &ray->vector, &collision) &&
			(ray->t > collision.t || (ray->t == collision.t && ray->feature_type > feature_type)))
		{
			ray->t = collision.t;
			ray->normal_k = collision.plane.n.k;
			ray->feature_type = feature_type;
		}
		features->count[feature_type] = 0;
	}

	return;
}

/* Counts which of the pieces' features the list has room for, from this BSP's
on. (last: the last BSP's: its pieces without any are left out. Those of the BSPs
before it are all in the list, for they were asked about as if it were so.) */
static void n64_place_count(
	struct n64_pill_place *place,
	unsigned long *word,
	unsigned long const *last)
{
	long spheres = place->rooms[_collision_feature_sphere];
	long cylinders = place->rooms[_collision_feature_cylinder];
	long prisms = place->rooms[_collision_feature_prism];
	unsigned long *to = word;

	while (word < place->word_end)
	{
		struct n64_place_bsp const *here = &place->bsps[*word & ((1 << N64_PLACE_COUNT_SHIFT) - 1)];
		unsigned long *first = to;
		unsigned long *end = word + 1 + (*word >> N64_PLACE_COUNT_SHIFT);
		real height = place->height;
		boolean tall;

		if (!here->bsp)
		{
			real_point3d base;
			real width;

			biped_get_physics_pill(here->object_index, &base, &height, &width);
			height += place->height;
		}
		/* (a pill without height, a ball, has fewer features) */
		tall = height > 0.0f;
		for (to++, word++; word < end; word++)
		{
			unsigned long const type = *word >> 30;
			long const index = *word & N64_PLACE_PIECE_INDEX;
			unsigned long features = 0;
			long taken;

			if (type == _collision_feature_sphere)
			{
				taken = MIN(spheres, tall ? 2 : 1);
				features = taken;
				spheres -= taken;
				if (cylinders && tall)
				{
					features |= 1 << 2;
					cylinders--;
				}
			}
			else if (type == _collision_feature_cylinder)
			{
				short has = cylinders | prisms ? n64_place_edge_features(place, here, index) : 0;

				if (has)
				{
					taken = MIN(cylinders, tall ? 2 : 1);
					features = taken << 2;
					cylinders -= taken;
				}
				if (has == 2 && tall)
				{
					taken = MIN(prisms, 2);
					features |= taken << 4;
					prisms -= taken;
				}
			}
			else if (prisms)
			{
				features = 1 << 4;
				prisms--;
			}
			if (features || first != last)
				*to++ = type << 30 | features << N64_PLACE_PIECE_BITS | index;
		}
		*first = (to - first - 1) << N64_PLACE_COUNT_SHIFT | (*first & ((1 << N64_PLACE_COUNT_SHIFT) - 1));
	}
	place->rooms[_collision_feature_sphere] = spheres;
	place->rooms[_collision_feature_cylinder] = cylinders;
	place->rooms[_collision_feature_prism] = prisms;
	place->word_end = to;

	return;
}

/* adds the pieces of the BSP that its walk found, the vertices first, then the
edges and the surfaces, as collision_bsp_get_features_in_sphere takes them */
static void n64_place_add_pieces(
	struct n64_pill_place *place,
	short bsp_index,
	struct collision_bsp_test_sphere_result const *result)
{
	unsigned long *first = place->word_end;
	unsigned long *word = first + 1;
	long const *index;
	short type;

	for (index = result->vertex_indices; index < result->vertex_indices + result->vertex_count; )
		*word++ = (unsigned long)N64_VERTEX_FEATURES << N64_PLACE_PIECE_BITS | *index++;
	for (index = result->edge_indices; index < result->edge_indices + result->edge_count; )
		*word++ = 1UL << 30 | (unsigned long)N64_EDGE_FEATURES << N64_PLACE_PIECE_BITS | *index++;
	for (index = result->surface_indices; index < result->surface_indices + result->surface_count; )
		*word++ = 2UL << 30 | (unsigned long)N64_SURFACE_FEATURES << N64_PLACE_PIECE_BITS | *index++;
	*first = (word - first - 1) << N64_PLACE_COUNT_SHIFT | bsp_index;
	place->word_end = word;

	if (!place->counted)
	{
		/* (as many as they have at most) */
		place->rooms[_collision_feature_sphere] -= 2 * result->vertex_count;
		place->rooms[_collision_feature_cylinder] -= result->vertex_count + 2 * result->edge_count;
		place->rooms[_collision_feature_prism] -= 2 * result->edge_count + result->surface_count;
		if (place->rooms[_collision_feature_sphere] >= 0 &&
			place->rooms[_collision_feature_cylinder] >= 0 &&
			place->rooms[_collision_feature_prism] >= 0)
		{
			return;
		}
		place->counted = TRUE;
		for (type = 0; type < NUMBER_OF_COLLISION_FEATURE_TYPES; type++)
			place->rooms[type] = MAXIMUM_COLLISION_FEATURES_PER_TEST;
		n64_place_count(place, place->words, first);
	}
	else
	{
		n64_place_count(place, first, first);
	}

	return;
}

/* the place looked at from now on (its BSPs are noted next) */
void n64_place_begin(
	struct n64_pill_place *place)
{
	short type;

	/* (room for the BSPs of this one: more than it meets) */
	if (place->bsp_count > MAXIMUM_N64_PLACE_BSPS / 2)
		place->bsp_count = 0;
	place->word_end = place->words;
	place->noted_count = 0;
	place->next_noted = 0;
	place->full = FALSE;
	place->counted = FALSE;
	for (type = 0; type < NUMBER_OF_COLLISION_FEATURE_TYPES; type++)
		place->rooms[type] = MAXIMUM_COLLISION_FEATURES_PER_TEST;

	return;
}

/* a BSP (NULL: a body) that the place's sphere may reach: known from a place
before, or new */
void n64_place_note_bsp(
	struct n64_pill_place *place,
	struct collision_bsp const *bsp,
	real_matrix4x3 const *matrix,
	long object_index)
{
	struct n64_place_bsp *here = place->bsps;

	while (here < place->bsps + place->bsp_count &&
		(here->bsp != bsp || here->matrix != matrix || here->object_index != object_index))
	{
		here++;
	}
	if (here == place->bsps + place->bsp_count)
	{
		if (place->bsp_count == MAXIMUM_N64_PLACE_BSPS)
		{
			place->full = TRUE;
			return;
		}
		place->bsp_count++;
		here->bsp = bsp;
		here->matrix = matrix;
		here->object_index = object_index;
		here->inverted = FALSE;
	}
	if (place->noted_count == MAXIMUM_N64_PLACE_BSPS)
		place->full = TRUE;
	else
		place->noted[place->noted_count++] = here - place->bsps;

	return;
}

/* the level: walked already */
void n64_place_note_level(
	struct n64_pill_place *place,
	struct collision_bsp const *bsp,
	struct collision_bsp_test_sphere_result const *result)
{
	struct n64_place_bsp *here;

	n64_place_note_bsp(place, bsp, NULL, NONE);
	here = &place->bsps[place->noted[place->next_noted]];
	here->inverse = *global_identity4x3;
	n64_place_add_pieces(place, place->noted[place->next_noted++], result);

	return;
}

/* whether the BSP's ball or its box (collision_bsp_definitions.h) is farther from
the point, both in the BSP's space, than the radius. FALSE too: it has none */
static boolean n64_place_bsp_beyond(
	struct collision_bsp const *bsp,
	real_point3d const *point,
	real radius)
{
	real ball_radius = N64_BSP_BALL_RADIUS(bsp);
	real x = point->x - N64_BSP_BALL_X(bsp);
	real y = point->y - N64_BSP_BALL_Y(bsp);
	real z = point->z - N64_BSP_BALL_Z(bsp);
	real reach = radius + ball_radius;

	return ball_radius != 0.0f &&
		(x * x + y * y + z * z > reach * reach || n64_bsp_box_out_of_sphere(bsp, point, radius));
}

/* an object's BSP: the pieces that the place's sphere reaches (as in
collision_model_get_features_in_sphere). FALSE: none */
static boolean n64_place_walk_bsp(
	struct n64_pill_place *place,
	struct n64_place_bsp *here)
{
	real_point3d center;
	real radius;

	if (!here->inverted)
	{
		here->inverted = TRUE;
		matrix4x3_inverse(here->matrix, &here->inverse);
	}
	matrix4x3_transform_point(&here->inverse, &place->center, &center);
	radius = here->inverse.scale * place->radius;
	if (n64_place_bsp_beyond(here->bsp, &center, radius))
		return FALSE;

	return collision_bsp_test_sphere(here->bsp, 0, NULL, &center, radius, place->result);
}

/* adds the next BSP's pieces to the place's. FALSE: there are no more */
static boolean n64_place_more(
	struct n64_pill_place *place)
{
	while (place->next_noted < place->noted_count &&
		(!place->counted || place->rooms[0] || place->rooms[1] || place->rooms[2]))
	{
		short bsp_index = place->noted[place->next_noted++];
		struct n64_place_bsp *here = &place->bsps[bsp_index];

		if (!here->bsp)
		{
			/* (a body has a vertex's features) */
			place->result->vertex_count = 1;
			place->result->vertex_indices[0] = 0;
			place->result->edge_count = 0;
			place->result->surface_count = 0;
		}
		else if (!n64_place_walk_bsp(place, here))
		{
			continue;
		}
		n64_place_add_pieces(place, bsp_index, place->result);
		return TRUE;
	}

	return FALSE;
}

/* the sieve in the space of a BSP; FALSE: all its points are far from it */
static boolean n64_place_sieve_enter(
	struct n64_pill_place const *place,
	struct n64_place_sieve *sieve,
	struct n64_place_bsp const *here)
{
	real scale = here->inverse.scale;
	short point_index;

	sieve->bsp = here->bsp;
	sieve->level = here->matrix == NULL;
	sieve->sure = sieve->points_only && !sieve->level && scale == 1.0f;
	sieve->far_count = 0;
	if (!sieve->bsp)
		return TRUE;
	sieve->up = here->inverse.up;
	sieve->under = (sieve->reach + N64_PLACE_SLOP) * scale;
	sieve->width = place->width * scale + sieve->under;
	sieve->inner_width = (place->width - N64_PLACE_SLOP) * scale;
	sieve->height = place->height * scale;
	sieve->local_rise = sieve->rise * scale;
	sieve->top = sieve->height + sieve->local_rise;
	sieve->around = sieve->top * 0.5f + sieve->width;
	sieve->around_squared = sieve->around * sieve->around;
	for (point_index = 0; point_index < sieve->point_count; point_index++)
	{
		struct n64_place_point *point = &sieve->points[point_index];

		matrix4x3_transform_point(&here->inverse, &point->point, &point->local);
		point_from_line3d(&point->local, &sieve->up, sieve->top * 0.5f, &point->middle);
		if (!sieve->level && n64_place_bsp_beyond(here->bsp, &point->middle, sieve->around))
		{
			struct n64_place_point far = *point;

			*point = sieve->points[sieve->far_count];
			sieve->points[sieve->far_count++] = far;
		}
	}

	return sieve->far_count < sieve->point_count;
}

/* the sieve's point for a ray, as far as its closest hit so far */
static void n64_place_sieve_ray(
	struct n64_pill_place const *place,
	struct n64_place_sieve *sieve,
	struct n64_place_ray const *ray)
{
	real t = MIN(ray->t, 1.0f);
	real way = ray->down ? t : t * 0.5f;

	point_from_line3d(&ray->point, &ray->vector, way, &sieve->points->point);
	sieve->rise = ray->down ? place->distance * way : 0.0f;
	sieve->reach = ray->down ? 0.0f : place->distance * way;

	return;
}

/* goes through the place's pieces: the points (those a feature holds are
taken out), or the ray */
static void n64_place_sift(
	struct n64_pill_place *place,
	struct n64_place_sieve *sieve,
	struct n64_place_ray *ray,
	boolean *test_point_asked)
{
	struct collision_feature_list *features = place->features;
	unsigned long const *word;
	unsigned long const *word_end;

	sieve->points_only = !ray;
	for (word = place->words; word < place->word_end || n64_place_more(place); word = word_end)
	{
		struct n64_place_bsp const *here = &place->bsps[*word & ((1 << N64_PLACE_COUNT_SHIFT) - 1)];
		boolean near = n64_place_sieve_enter(place, sieve, here);

		word_end = word + 1 + (*word >> N64_PLACE_COUNT_SHIFT);
		for (word++; near; word++)
		{
			real t = ray ? ray->t : 0.0f;

			if (sieve->bsp)
				word = n64_points_next_near_piece(place, here, sieve, word, word_end);
			if (word < word_end)
			{
				short feature_type;

				n64_place_make_features(place, here, *word >> 30, *word & N64_PLACE_PIECE_INDEX);
				for (feature_type = 0; feature_type < NUMBER_OF_COLLISION_FEATURE_TYPES; feature_type++)
				{
					short room = *word >> (N64_PLACE_PIECE_BITS + 2 * feature_type) & 3;

					features->count[feature_type] = MIN(features->count[feature_type], room);
				}
				if (ray)
					n64_ray_ask_features(ray, features);
				else
					n64_points_ask_features(sieve, features);
			}
			if (ray)
			{
				if (ray->t < t)
				{
					n64_place_sieve_ray(place, sieve, ray);
					near = n64_place_sieve_enter(place, sieve, here);
				}
			}
			else if (sieve->point_count <= N64_FEW_PLACE_POINTS && !*test_point_asked)
			{
				struct n64_place_point *point = sieve->points;

				*test_point_asked = TRUE;
				sieve->far_count = 0;
				while (point < sieve->points + sieve->point_count)
				{
					if (collision_test_point(place->flags, &point->point, place->ignore_object_index))
						*point = sieve->points[--sieve->point_count];
					else
						point++;
				}
			}
			if (!sieve->point_count)
				return;
			if (word >= word_end || sieve->far_count == sieve->point_count)
				break;
		}
	}

	return;
}

/* the points that no feature of the place's list holds: they come first, their
number. *test_point_asked: collision_test_point has found them free too */
short n64_place_ask(
	struct n64_pill_place *place,
	struct n64_place_point *points,
	short point_count,
	boolean *test_point_asked)
{
	struct n64_place_sieve sieve;

	sieve.points = points;
	sieve.point_count = point_count;
	sieve.rise = 0.0f;
	sieve.reach = 0.0f;
	n64_place_sift(place, &sieve, NULL, test_point_asked);

	return sieve.point_count;
}

/* the ray's closest hit on a feature of the place's list */
void n64_place_cast(
	struct n64_pill_place *place,
	struct n64_place_ray *ray)
{
	struct n64_place_sieve sieve;
	struct n64_place_point point;

	ray->t = REAL_MAX;
	ray->feature_type = NONE;
	sieve.points = &point;
	sieve.point_count = 1;
	n64_place_sieve_ray(place, &sieve, ray);
	n64_place_sift(place, &sieve, ray, NULL);

	return;
}

#endif

void collision_bsp_get_features_in_sphere(
	struct collision_bsp const *bsp,
	struct collision_bsp_test_sphere_result const *result,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features)
{
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 429, features->count[_collision_feature_sphere]>=0 && features->count[_collision_feature_sphere]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 430, features->count[_collision_feature_cylinder]>=0 && features->count[_collision_feature_cylinder]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 431, features->count[_collision_feature_prism]>=0 && features->count[_collision_feature_prism]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);

	{
		long feature_index;
		for (feature_index = 0; feature_index < result->vertex_count; feature_index++)
		{
			collision_features_from_vertex(bsp, result->vertex_indices[feature_index], matrix, height, width, object_index, features);
		}
	}

	{
		long feature_index;
		for (feature_index = 0; feature_index < result->edge_count; feature_index++)
		{
			collision_features_from_edge(bsp, result->edge_indices[feature_index], matrix, height, width, object_index, features);
		}
	}

	{
		long feature_index;
		for (feature_index = 0; feature_index < result->surface_count; feature_index++)
		{
			collision_features_from_surface(bsp, result->surface_indices[feature_index], matrix, height, width, object_index, features);
		}
	}

	return;
}

boolean collision_features_test_point(
	struct collision_feature_list const *features,
	real_point3d const *point,
	struct collision_plane *collision)
{
	real_plane3d deepest_feature_plane;
	real_plane3d feature_plane;
	real deepest_feature_depth;
	real feature_depth;
	short deepest_feature_type;
	short deepest_feature_index;
	short feature_type;
	short feature_index;

	deepest_feature_type = NONE;
	deepest_feature_index = NONE;
	deepest_feature_depth = REAL_MIN;

	for (feature_type = 0; feature_type < NUMBER_OF_COLLISION_FEATURE_TYPES; feature_type++)
	{
		for (feature_index = 0; feature_index < features->count[feature_type]; feature_index++)
		{
			if (((feature_type == _collision_feature_sphere && collision_sphere_test_point(&features->spheres[feature_index], point, &feature_depth, &feature_plane)) ||
				(feature_type == _collision_feature_cylinder && collision_cylinder_test_point(&features->cylinders[feature_index], point, &feature_depth, &feature_plane)) ||
				(feature_type == _collision_feature_prism && collision_prism_test_point(&features->prisms[feature_index], point, &feature_depth, &feature_plane))) && deepest_feature_depth < feature_depth)
			{
				deepest_feature_type = feature_type;
				deepest_feature_index = feature_index;
				deepest_feature_depth = feature_depth;
				deepest_feature_plane = feature_plane;
			}
		}
	}

	if (deepest_feature_type != NONE)
	{
		collision->t = deepest_feature_depth;
		collision->plane = deepest_feature_plane;
		switch (deepest_feature_type)
		{
		case _collision_feature_sphere:
		{
			struct collision_sphere const *sphere = &features->spheres[deepest_feature_index];

			collision->object_index = sphere->object_index;
			collision->surface_index = sphere->surface_index;
			collision->flags = sphere->flags;
			collision->breakable_surface_index = sphere->breakable_surface_index;
			collision->material_index = sphere->material_index;
			break;
		}
		case _collision_feature_cylinder:
		{
			struct collision_cylinder const *cylinder = &features->cylinders[deepest_feature_index];

			collision->object_index = cylinder->object_index;
			collision->surface_index = cylinder->surface_index;
			collision->flags = cylinder->flags;
			collision->breakable_surface_index = cylinder->breakable_surface_index;
			collision->material_index = cylinder->material_index;
			break;
		}
		case _collision_feature_prism:
		{
			struct collision_prism const *prism = &features->prisms[deepest_feature_index];

			collision->object_index = prism->object_index;
			collision->surface_index = prism->surface_index;
			collision->flags = prism->flags;
			collision->breakable_surface_index = prism->breakable_surface_index;
			collision->material_index = prism->material_index;
			break;
		}
		default:
			return TRUE;
		}

		return TRUE;
	}

	return FALSE;
}

#ifdef HALO_N64
/* From here on the small vector functions are in place: a biped's step tests its
move against dozens of features, and spent as much on these calls as on the
tests. The same sums in the same order. */
static __inline__ __attribute__((always_inline)) real n64_dot_product3d(
	real_vector3d const *a,
	real_vector3d const *b)
{
	return a->i*b->i + a->j*b->j + a->k*b->k;
}

static __inline__ __attribute__((always_inline)) real n64_magnitude_squared3d(
	real_vector3d const *v)
{
	return v->i*v->i + v->j*v->j + v->k*v->k;
}

static __inline__ __attribute__((always_inline)) void n64_vector_from_points3d(
	real_point3d const *a,
	real_point3d const *b,
	real_vector3d *result)
{
	result->i = b->x-a->x;
	result->j = b->y-a->y;
	result->k = b->z-a->z;
}

static __inline__ __attribute__((always_inline)) void n64_point_from_line3d(
	real_point3d const *p,
	real_vector3d const *v,
	real t,
	real_point3d *result)
{
	result->x = v->i*t + p->x;
	result->y = v->j*t + p->y;
	result->z = v->k*t + p->z;
}

#define dot_product3d n64_dot_product3d
#define magnitude_squared3d n64_magnitude_squared3d
#define vector_from_points3d n64_vector_from_points3d
#define point_from_line3d n64_point_from_line3d
#define N64_FEATURE_TEST __attribute__((hot, optimize("O2")))
#else
#define N64_FEATURE_TEST
#endif

N64_FEATURE_TEST boolean collision_features_test_vector(
	struct collision_feature_list const *features,
	real_point3d const *point,
	real_vector3d const *vector,
	struct collision_plane *collision)
{
	struct collision_feature const *feature;
	real_plane3d closest_feature_plane;
	real_plane3d feature_plane;
	real closest_feature_t;
	real feature_t;
	short closest_feature_type;
	short closest_feature_index;
	short feature_type;
	short feature_index;

	closest_feature_type = NONE;
	closest_feature_index = NONE;
	closest_feature_t = REAL_MAX;

#ifdef HALO_N64
	/* (the same tests in the same order, type by type; a prism facing away
	from the move is passed over untested, as its hit would be dropped: a hit
	counts only on a face the move runs into, and a prism's face is its plane.
	Half the prisms of a pill's edges face away, and their test costs a
	divide per edge) */
	(void)feature_type;
	for (feature_index = 0; feature_index < features->count[_collision_feature_sphere]; feature_index++)
	{
		if (collision_sphere_test_vector(&features->spheres[feature_index], point, vector, &feature_t, &feature_plane) &&
			closest_feature_t > feature_t &&
			dot_product3d(vector, &feature_plane.n) < -_real_epsilon)
		{
			closest_feature_t = feature_t;
			closest_feature_type = _collision_feature_sphere;
			closest_feature_index = feature_index;
			closest_feature_plane = feature_plane;
		}
	}
	for (feature_index = 0; feature_index < features->count[_collision_feature_cylinder]; feature_index++)
	{
		if (collision_cylinder_test_vector(&features->cylinders[feature_index], point, vector, &feature_t, &feature_plane) &&
			closest_feature_t > feature_t &&
			dot_product3d(vector, &feature_plane.n) < -_real_epsilon)
		{
			closest_feature_t = feature_t;
			closest_feature_type = _collision_feature_cylinder;
			closest_feature_index = feature_index;
			closest_feature_plane = feature_plane;
		}
	}
	for (feature_index = 0; feature_index < features->count[_collision_feature_prism]; feature_index++)
	{
		struct collision_prism const *prism = &features->prisms[feature_index];

		if (dot_product3d(vector, &prism->plane.n) < -_real_epsilon &&
			collision_prism_test_vector(prism, point, vector, &feature_t, &feature_plane) &&
			closest_feature_t > feature_t)
		{
			closest_feature_t = feature_t;
			closest_feature_type = _collision_feature_prism;
			closest_feature_index = feature_index;
			closest_feature_plane = feature_plane;
		}
	}
#else
	for (feature_type = 0; feature_type < NUMBER_OF_COLLISION_FEATURE_TYPES; feature_type++)
	{
		for (feature_index = 0; feature_index < features->count[feature_type]; feature_index++)
		{
			if (((feature_type == _collision_feature_sphere && collision_sphere_test_vector(&features->spheres[feature_index], point, vector, &feature_t, &feature_plane)) ||
				(feature_type == _collision_feature_cylinder && collision_cylinder_test_vector(&features->cylinders[feature_index], point, vector, &feature_t, &feature_plane)) ||
				(feature_type == _collision_feature_prism && collision_prism_test_vector(&features->prisms[feature_index], point, vector, &feature_t, &feature_plane))) &&
				closest_feature_t > feature_t)
			{
				if (dot_product3d(vector, &feature_plane.n) < -_real_epsilon)
				{
					closest_feature_t = feature_t;
					closest_feature_type = feature_type;
					closest_feature_index = feature_index;
					closest_feature_plane = feature_plane;
				}
			}
		}
	}
#endif

	if (closest_feature_type != NONE)
	{
		collision->t = closest_feature_t;
		point_from_line3d(point, vector, closest_feature_t, &collision->point);
		collision->plane = closest_feature_plane;
		switch (closest_feature_type)
		{
		case _collision_feature_sphere:
			feature = (struct collision_feature const *)&features->spheres[closest_feature_index];
			break;
		case _collision_feature_cylinder:
			feature = (struct collision_feature const *)&features->cylinders[closest_feature_index];
			break;
		case _collision_feature_prism:
			feature = (struct collision_feature const *)&features->prisms[closest_feature_index];
			break;
		default:
			return TRUE;
		}

		collision->object_index = feature->object_index;
		collision->surface_index = feature->surface_index;
		collision->flags = feature->flags;
		collision->breakable_surface_index = feature->breakable_surface_index;
		collision->material_index = feature->material_index;

		return TRUE;
	}

	collision->t = 1.0f;
	collision->point.x = point->x + vector->i;
	collision->point.y = point->y + vector->j;
	collision->point.z = point->z + vector->k;

	return FALSE;
}

void render_debug_collision_features(
	struct collision_feature_list const *features)
{
	short feature_index;

	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 1108, features->count[_collision_feature_sphere]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 1109, features->count[_collision_feature_cylinder]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);
	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 1110, features->count[_collision_feature_prism]<=MAXIMUM_COLLISION_FEATURES_PER_TEST);

	for (feature_index = 0; feature_index < features->count[_collision_feature_prism]; feature_index++)
	{
		render_debug_collision_prism(&features->prisms[feature_index], global_real_argb_blue);
	}

	for (feature_index = 0; feature_index < features->count[_collision_feature_cylinder]; feature_index++)
	{
		render_debug_collision_cylinder(&features->cylinders[feature_index], global_real_argb_green);
	}

	for (feature_index = 0; feature_index < features->count[_collision_feature_sphere]; feature_index++)
	{
		render_debug_collision_sphere(&features->spheres[feature_index], global_real_argb_red);
	}

	return;
}

/* ---------- private code */

boolean collision_sphere_test_point(
	struct collision_sphere const *sphere,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane)
{
	real_vector3d w;
	real distance_squared;
	real distance;

	vector_from_points3d(&sphere->center, point, &w);
	distance_squared = magnitude_squared3d(&w);
	if (distance_squared < sphere->radius * sphere->radius)
	{
		distance = square_root(distance_squared);
		if (distance > 0.0f)
		{
			scale_vector3d(&w, 1.0f / distance, &plane->n);
		}
		else
		{
			set_real_vector3d(&plane->n, 0.0f, 0.0f, 1.0f);
		}

		plane->d = dot_product3d((real_vector3d const *)&sphere->center, &plane->n) + sphere->radius;
		*depth = sphere->radius - distance;
		return TRUE;
	}

	return FALSE;
}

boolean collision_cylinder_test_point(
	struct collision_cylinder const *cylinder,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane)
{
	real_vector3d w;
	real_vector3d scaled_height;
	real height_squared;
	real height_distance;
	real radial_distance;

	vector_from_points3d(&cylinder->base, point, &w);
	height_distance = dot_product3d(&w, &cylinder->height);
	if (height_distance >= 0.0f)
	{
		height_squared = magnitude_squared3d(&cylinder->height);
		if (height_distance <= height_squared &&
			magnitude_squared3d(&w) * height_squared - height_distance * height_distance < cylinder->width * cylinder->width * height_squared)
		{
			if (height_squared > 0.0f)
			{
				scale_vector3d(&cylinder->height, height_distance / height_squared, &scaled_height);
				subtract_vectors3d(&w, &scaled_height, &plane->n);
			}
			else
			{
				plane->n = w;
			}

			radial_distance = normalize3d(&plane->n);
			if (radial_distance == 0.0f)
			{
				set_real_vector3d(&plane->n, 0.0f, 0.0f, 1.0f);
			}

			plane->d = dot_product3d((real_vector3d const *)&cylinder->base, &plane->n) + cylinder->width;
			*depth = cylinder->width - radial_distance;
			return TRUE;
		}
	}

	return FALSE;
}

boolean collision_prism_test_point(
	struct collision_prism const *prism,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane)
{
	real_point3d point_on_plane;
	real_point2d point2d;
	real_vector2d vector0;
	real_vector2d vector1;
	real distance;
	long point_index;
	long next_point_index;

	distance = plane3d_distance_to_point(&prism->plane, point);
	if (distance >= 0.0f)
	{
		if (distance < prism->height)
		{
			point_from_line3d(point, &prism->plane.n, -distance, &point_on_plane);
			project_point3d(&point_on_plane, prism->projection_axis, prism->projection_sign, &point2d);

			for (point_index = 0; point_index < prism->point_count; point_index++)
			{
				next_point_index = point_index + 1 < prism->point_count ? point_index + 1 : 0;
				vector_from_points2d(&point2d, &prism->points[point_index], &vector0);
				vector_from_points2d(&point2d, &prism->points[next_point_index], &vector1);
				if (cross_product2d(&vector0, &vector1) < 0.0f)
				{
					return FALSE;
				}
			}

			plane->n = prism->plane.n;
			plane->d = prism->plane.d + prism->height;
			*depth = prism->height - distance;

			return TRUE;
		}
	}

	return FALSE;
}

N64_FEATURE_TEST boolean collision_sphere_test_vector(
	struct collision_sphere const *sphere,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane)
{
	real_vector3d w;
	real_vector3d point_on_vector;
	real distance;
	real projection;
	real vector_squared;
	real discriminant;
	boolean result;

	result = FALSE;
	vector_from_points3d(point, &sphere->center, &w);
	distance = magnitude_squared3d(&w) - sphere->radius * sphere->radius;
	if (distance <= 0.0f)
	{
		*t = 0.0f;
		result = TRUE;
	}
	else
	{
		projection = dot_product3d(&w, vector);
		if (projection > 0.0f)
		{
			vector_squared = magnitude_squared3d(vector);
			discriminant = projection * projection - vector_squared * distance;
			if (discriminant >= 0.0f)
			{
				projection -= square_root(discriminant);
				if (projection <= vector_squared)
				{
					*t = projection / vector_squared;
					result = TRUE;
				}
			}
		}
	}

	if (result)
	{
		scale_vector3d(vector, *t, &point_on_vector);
		subtract_vectors3d(&point_on_vector, &w, &plane->n);
		if (normalize3d(&plane->n) == 0.0f)
		{
			set_real_vector3d(&plane->n, 0.0f, 0.0f, 1.0f);
		}

		plane->d = dot_product3d((real_vector3d const *)&sphere->center, &plane->n) + sphere->radius;
	}

	return result;
}

N64_FEATURE_TEST boolean collision_cylinder_test_vector(
	struct collision_cylinder const *cylinder,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane)
{
	real_vector3d w;
	real_point3d point_on_vector;
	real height_squared;
	real height_vector;
	real height_w;
	real vector_squared;
	real vector_w;
	real w_squared;
	real width_squared;
	real quadratic_a;
	real quadratic_b;
	real quadratic_c;
	real discriminant;
	real inverse_quadratic_a;
	real minimum_t;
	real maximum_t;
	real bottom_t;
	real top_t;
	real height_t;

	height_squared = magnitude_squared3d(&cylinder->height);
	height_vector = dot_product3d(&cylinder->height, vector);
	vector_squared = magnitude_squared3d(vector);
	quadratic_a = height_squared * vector_squared - height_vector * height_vector;
	if (quadratic_a == 0.0f)
	{
		return FALSE;
	}

	vector_from_points3d(&cylinder->base, point, &w);
	vector_w = dot_product3d(vector, &w);
	height_w = dot_product3d(&cylinder->height, &w);
	w_squared = magnitude_squared3d(&w);
	width_squared = cylinder->width * cylinder->width;
	quadratic_b = height_w * height_vector - height_squared * vector_w;
	quadratic_c = (w_squared - width_squared) * height_squared - height_w * height_w;
	discriminant = quadratic_b * quadratic_b - quadratic_a * quadratic_c;
	if (discriminant < 0.0f)
	{
		return FALSE;
	}

	discriminant = square_root(discriminant);
	inverse_quadratic_a = 1.0f / quadratic_a;
	minimum_t = (quadratic_b - discriminant) * inverse_quadratic_a;
	maximum_t = (quadratic_b + discriminant) * inverse_quadratic_a;
	if (minimum_t > 1.0f || maximum_t < 0.0f)
	{
		return FALSE;
	}

	if (minimum_t < 0.0f)
	{
		minimum_t = 0.0f;
	}
	if (maximum_t > 1.0f)
	{
		maximum_t = 1.0f;
	}
	if (height_vector != 0.0f)
	{
		bottom_t = -height_w / height_vector;
		top_t = (height_squared - height_w) / height_vector;
		if (height_vector > 0.0f)
		{
			if (minimum_t < bottom_t)
			{
				minimum_t = bottom_t;
			}
			maximum_t = MIN(maximum_t, top_t);
		}
		else
		{
			if (minimum_t < top_t)
			{
				minimum_t = top_t;
			}
			maximum_t = MIN(maximum_t, bottom_t);
		}

		if (minimum_t > maximum_t)
		{
			return FALSE;
		}
	}
	else if (height_w < 0.0f || height_w > height_squared)
	{
		return FALSE;
	}

	*t = minimum_t;
	point_from_line3d((real_point3d const *)&w, vector, minimum_t, &point_on_vector);
	height_t = -(dot_product3d((real_vector3d const *)&point_on_vector, &cylinder->height) / height_squared);
	point_from_line3d(&point_on_vector, &cylinder->height, height_t, (real_point3d *)&plane->n);
	if (normalize3d(&plane->n) == 0.0f)
	{
		set_real_vector3d(&plane->n, 1.0f, 0.0f, 0.0f);
	}

	plane->d = dot_product3d((real_vector3d const *)&cylinder->base, &plane->n) + cylinder->width;

	return TRUE;
}

N64_FEATURE_TEST boolean collision_prism_test_vector(
	struct collision_prism const *prism,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane)
{

	real t_out = 0.0f;
	real t_in = 1.0f;
	real d = dot_product3d((real_vector3d const *)point, &prism->plane.n) - prism->plane.d;
	real vn = prism->plane.n.k*vector->k;
	vn += prism->plane.n.j*vector->j;
	vn += prism->plane.n.i*vector->i;

	if (vn != 0.0f)
	{
		real oovn = 1.0f / vn;
		real t0 = -oovn * d;
		real t1 = -oovn * (d - prism->height);

		if (vn > 0.0f)
		{
			if (t_out < t0)
			{
				t_out = t0;
			}
			t_in = MIN(t_in, t1);
		}
		else
		{
			if (t_out < t1)
			{
				t_out = t1;
			}
			t_in = MIN(t_in, t0);
		}

		if (t_out > t_in)
		{
			return FALSE;
		}
	}
	else if (d < 0.0f || d >= prism->height)
	{
		return FALSE;
	}

	{
		real_point3d p3d;
		real_vector3d v3d;
		real_point2d p2d;
		real_vector2d v2d;
		long point_index;

		point_from_line3d(point, &prism->plane.n, -d, &p3d);
		point_from_line3d((real_point3d const *)vector, &prism->plane.n, -vn, (real_point3d *)&v3d);
		project_point3d(&p3d, prism->projection_axis, prism->projection_sign, &p2d);
		project_point3d((real_point3d const *)&v3d, prism->projection_axis, prism->projection_sign, (real_point2d *)&v2d);

		for (point_index = 0; point_index < prism->point_count; point_index++)
		{
			real vw;
			real wx;
			real_vector2d w;
			real_vector2d x;

			long next_point_index = point_index + 1 >= prism->point_count ? 0 : point_index + 1;
			real_point2d const *p0 = &prism->points[point_index];
			real_point2d const *p1 = &prism->points[next_point_index];

			vector_from_points2d(p0, p1, &w);
			vector_from_points2d(p0, &p2d, &x);
			vw = cross_product2d(&v2d, &w);
			wx = cross_product2d(&w, &x);

			if (vw != 0.0f)
			{
				real t_edge = wx / vw;
				
				if (vw < 0.0f)
				{
					if (t_out < t_edge)
					{
						t_out = t_edge;
					}
				}
				else
				{
					if (t_in > t_edge)
					{
						t_in = t_edge;
					}
				}

				if (t_out > t_in)
				{
					return FALSE;
				}
			}
			else
			{
				if (wx < 0.0f)
				{
					return FALSE;
				}
			}
		}

		*t = t_out;
		plane->n = prism->plane.n;
		plane->d = prism->plane.d + prism->height;
	}

	return TRUE;
}

void render_debug_collision_sphere(
	struct collision_sphere const *sphere,
	real_argb_color const *color)
{
	render_debug_sphere(TRUE, &sphere->center, sphere->radius, color);
	return;
}

void render_debug_collision_cylinder(
	struct collision_cylinder const *cylinder,
	real_argb_color const *color)
{
	render_debug_cylinder(TRUE, &cylinder->base, &cylinder->height, cylinder->width, color);
	return;
}

void render_debug_collision_prism(
	struct collision_prism const *prism,
	real_argb_color const *color)
{
	real_point3d points[MAXIMUM_POINTS_PER_COLLISION_PRISM];
	short point_index;

	match_assert("c:\\halo\\SOURCE\\physics\\collision_features.c", 1079, prism->point_count<=MAXIMUM_POINTS_PER_COLLISION_PRISM);

	for (point_index = 0; point_index < prism->point_count; point_index++)
	{
		project_point2d(&prism->points[point_index], &prism->plane, prism->projection_axis, prism->projection_sign, &points[point_index]);
		point_from_line3d(&points[point_index], &prism->plane.n, prism->height, &points[point_index]);
	}

	for (point_index = 0; point_index < prism->point_count; point_index++)
	{
		render_debug_line(TRUE, &points[point_index], &points[(point_index + 1) % prism->point_count], color);
	}

	return;
}
