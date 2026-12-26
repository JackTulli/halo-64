/*
N64_BODY_SMOOTH.H

Bodies drawn between their poses (n64_body_smooth.c).
*/

#ifndef __N64_BODY_SMOOTH_H
#define __N64_BODY_SMOOTH_H

struct n64_motion;

/* the bodies whose last pose is noted, and so the numbers of their motions */
#define N64_BODY_POSES 20

/* a new map: no pose is noted */
void n64_body_smooth_new_map(void);
/* a new frame: finds the bodies that are drawn moved in it */
void n64_body_smooth_begin(void);
/* a body's number this frame (from 1 to N64_BODY_POSES), if it is drawn
moved; 0: drawn as it was posed */
int n64_body_smooth_number(long object_index);
/* whether a body is drawn moved in these ticks, also where this frame has a
new pose; way (x y z): how far it is drawn from its pose in this frame */
int n64_body_smooth_way(long object_index, float *way);
/* the motion of that number, until the next call for another one */
const struct n64_motion *n64_body_smooth_motion(int number);

#endif
