/* See-through letters, for HUD STYLE ORIGINAL's notices: as Halo's are, at what
the N64's pixels need to stay readable -- the letter lets 30 % of the picture
through, its edge none. An IA4 texel is 3 bits of brightness and one that says
drawn; the same texels read as CI4 find both numbers in this palette (IA16),
so the RDP draws them in one cycle: from the texel's brightness and its one
bit alone it would need two. */
#ifndef N64_TEXT_GLASS_H
#define N64_TEXT_GLASS_H

/* a whole letter's alpha, of 255 */
#define TEXT_GLASS_ALPHA 178
#define GLASS(v) ((v) & 1 ? ((v) >> 1 << 5 | (v) >> 1 << 2 | (v) >> 2) << 8 | \
	(255 - ((v) * 17 * (255 - TEXT_GLASS_ALPHA) + 128) / 256) : 0)
static const uint16_t text_glass[16] __attribute__((aligned(16))) = {
	GLASS(0), GLASS(1), GLASS(2), GLASS(3), GLASS(4), GLASS(5), GLASS(6), GLASS(7),
	GLASS(8), GLASS(9), GLASS(10), GLASS(11), GLASS(12), GLASS(13), GLASS(14), GLASS(15),
};
#undef GLASS

/* the palette in TMEM's upper half: a texture's texels then have the lower
2048 bytes */
static inline void text_glass_load(void)
{
	rdpq_tex_upload_tlut((uint16_t *)text_glass, 0, 16);
	/* (n64_render.c upload_sprite) */
	rdpq_sync_load();
}

#endif
