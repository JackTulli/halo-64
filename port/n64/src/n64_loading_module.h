/*
N64_LOADING_MODULE.H

The loading screen: Halo's own, the image of the ring's inner surface (and
its "LOADING...") that a soft glow lights as it sweeps across, left to right,
with the load's progress, a faint trail behind it (the original's
source/interface/progress_bar.c, "glowy halo gravy"). The program keeps the
hooks and the screen's state (port/n64/src/n64_loading.c); its module,
rom:/loading.dso (port/n64/src/n64_loading_draw.c), draws it. Both the module
and the image are in memory only while a map loads: in a block of their own
while the map is read, then in the game's z-buffer, which nothing uses until
the round's first frame.
*/

#ifndef N64_LOADING_MODULE_H
#define N64_LOADING_MODULE_H

#include <stdint.h>
#include <surface.h>

#define N64_LOADING_ENTRIES "n64_loading_entries"

/* the image, rom:/ui/loading.bin (converted when the ROM is built from the
game's program on the player's disc: tools/n64/loading_image.py): a 16-byte
header (N64_LOADING_MAGIC, the sizes), then the image at 320x240 and again
at 160x120 (the trail's, softer), 4 bits a pixel (its 16 grey levels), two
pixels a byte, the left one in the high bits */
#define N64_LOADING_MAGIC 0x4C445331u /* "LDS1" */
#define N64_LOADING_WIDTH 320
#define N64_LOADING_HEIGHT 240
#define N64_LOADING_IMAGE_BYTES (N64_LOADING_WIDTH * N64_LOADING_HEIGHT / 2)
#define N64_LOADING_HALF_BYTES (N64_LOADING_IMAGE_BYTES / 4)
#define N64_LOADING_FILE_BYTES (16 + N64_LOADING_IMAGE_BYTES + N64_LOADING_HALF_BYTES)
/* the three palettes after the image (16 colours each, 16 bits a colour) */
#define N64_LOADING_PALETTE_BYTES (3 * 16 * 2)

/* the drawings remembered, for the trail */
#define N64_LOADING_HISTORY 8

/* the screen's state, the program's (it outlives the module, which is
loaded again where the image goes) */
struct n64_loading_state
{
	/* the load's progress, 0 to 1 (the program's hooks), and the glow's
	place as shown (following it smoothly, with a slight wobble, as the
	original's) */
	float progress, shown, wobble;
	/* the last drawings, the latest first: when (ticks), the glow's place
	and its brightness */
	unsigned long times[N64_LOADING_HISTORY];
	float places[N64_LOADING_HISTORY], glows[N64_LOADING_HISTORY];
	int drawings;
	/* the image, both sizes (the module's home), and the palettes (uncached) */
	const uint8_t *image, *half;
	uint16_t *palettes;
	/* the picture squeezed for a 16:9 television (the anamorphic picture) */
	int widescreen;
};

/* the image's file */
#define N64_LOADING_IMAGE "rom:/ui/loading.bin"

struct n64_loading_entries
{
	/* the image read into data (room bytes, aligned 16, after the module
	in its home) and the palettes made: 0 where the file is not right */
	int (*prepare)(struct n64_loading_state *state, uint8_t *data, unsigned long room);
	/* the load's progress, and a drawing if gap ms have passed since the
	last (0: at once): into the display's next picture (320x240, or a
	display in more detail), shown when the RDP is done with it */
	void (*step)(struct n64_loading_state *state, float progress, unsigned long gap);
};

#endif
