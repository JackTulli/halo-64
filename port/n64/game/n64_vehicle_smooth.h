/*
N64_VEHICLE_SMOOTH.H

Vehicles drawn between their physics steps (n64_vehicle_smooth.c).
*/

#ifndef __N64_VEHICLE_SMOOTH_H
#define __N64_VEHICLE_SMOOTH_H

struct n64_motion;

/* a new map (render_initialize_for_new_map): its kinds looked up again */
void n64_vehicle_smooth_new_map(void);
/* an object of the frame (gather_frame_objects): *motion its ultimate
parent's motion this frame (n64_vehicle_smooth_motion's number; 0: none,
drawn where the game keeps it) and *group its rule (n64.h) */
void n64_vehicle_smooth_object(long object_index, long ultimate_parent, signed char *motion, signed char *group);
/* the motion of that number this frame, for n64_render_set_motion; NULL for 0 */
const struct n64_motion *n64_vehicle_smooth_motion(int motion);
/* a view's eye (render_frame): moved with the vehicle its player rides */
void n64_vehicle_smooth_view(short local_player_index, float *position);
/* a point of an object (x, y, z: a real_point3d) moved as the object is
drawn this frame -- a HUD marker over a rider: hud.c, hud_nav_points.c --
else left as it is. Draw only: call it while a frame is drawn */
void n64_vehicle_smooth_point(long object_index, float *point);

#endif
