/*
 * Code that runs at boot, in the menus, at a map's load or on the crash
 * screen, not in a game's frames, kept apart from the code that does:
 * port/n64/halo64.ld places it with the cold code, so that a change here
 * moves nothing of a game's frames in the caches.
 */
#include <libdragon.h>
#include <malloc.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>

#include "n64.h"

/* (strtol, not sscanf: the program's one sscanf kept newlib's number
scanning in memory, about 13 KB of it) */
int n64_read_numbers(const char *text, int *numbers, int max)
{
	int count = 0;

	while (count < max)
	{
		char *end;
		long number = strtol(text, &end, 10);

		if (end == text)
			break;
		numbers[count++] = (int)number;
		text = end;
	}
	return count;
}

/* newlib's formatted output to a stream (libdragon's crash screen and
debugf use printf, fprintf, vprintf and vfprintf), taken through vsnprintf
and fwrite (port.json "ldflags": --wrap): the program keeps one copy of the
formatting code, the string one, not a second for streams (about 11 KB).
The text goes in a buffer on the stack: a line of 512 characters or more
is cut to 510 and a newline. The wrapper allocates nothing itself; the
stream's buffer (at its first use) and float formatting allocate as they
did under newlib's own vfprintf. The characters written, or -1 */
int __wrap_vfprintf(FILE *stream, const char *format, va_list arguments)
{
	char line[512];
	int length = vsnprintf(line, sizeof(line), format, arguments);
	size_t size;

	if (length < 0)
		return -1;
	size = (size_t)length;
	if (size >= sizeof(line))
	{
		size = sizeof(line) - 1;
		line[size - 1] = '\n';
	}
	return fwrite(line, 1, size, stream) == size ? (int)size : -1;
}

int __wrap_fprintf(FILE *stream, const char *format, ...)
{
	va_list arguments;
	int length;

	va_start(arguments, format);
	length = __wrap_vfprintf(stream, format, arguments);
	va_end(arguments);
	return length;
}

int __wrap_vprintf(const char *format, va_list arguments)
{
	return __wrap_vfprintf(stdout, format, arguments);
}

int __wrap_printf(const char *format, ...)
{
	va_list arguments;
	int length;

	va_start(arguments, format);
	length = __wrap_vfprintf(stdout, format, arguments);
	va_end(arguments);
	return length;
}

/* mallinfo (n64_heap_pieces, libdragon's sys_get_heap_stats) as
_mallinfo_r: newlib's mallinfo shares its file with malloc_stats, which kept
the integer stream formatting (about 6 KB) in memory */
struct mallinfo __wrap_mallinfo(void)
{
	return _mallinfo_r(_REENT);
}

/* ---------- a console without the Expansion Pak

The program and its tables fit in 4 MB, the menu's display and a map do not:
the game stopped on libdragon's crash screen, "Out of memory", which does not
say what the player can do. This page does. It comes before anything is on
the heap, and is drawn by the CPU with libdragon's 8x8 letters, as the crash
screen is: it calls only functions that the program has already, so nothing
of a game's frames moves for it. (Short, so that the heap's start keeps its
place too: halo64.ld.) */
void n64_expansion_pak_page(void)
{
	/* (two lines in letters of twice the size) */
	static const char text[] =
		"HALO 64 NEEDS\n"
		"THE EXPANSION PAK\n"
		"\n"
		"This console has 4 MB of memory.\n"
		"The game needs 8 MB.\n"
		"\n"
		"1. Turn the power OFF.\n"
		"2. Open the lid on top of the\n"
		"   console, at the front.\n"
		"3. Pull out the Jumper Pak (there\n"
		"   is a small tool for it).\n"
		"4. Press the Expansion Pak in\n"
		"   firmly and close the lid.\n"
		"\n"
		"Is it in already? Turn the power\n"
		"OFF and press it in again.\n"
		"In an emulator: see its settings.";
	int x = 24, y = 24, size = 2;
	surface_t *page;

	debugf("halo-n64: no Expansion Pak\n");
	display_init(RESOLUTION_320x240, DEPTH_16_BPP, 2, GAMMA_NONE, FILTERS_RESAMPLE);
	page = display_get();
	/* (two pixels a word) */
	graphics_fill_screen(page, color_to_packed16(RGBA32(0, 8, 24, 255)) * 0x10001u);
	graphics_set_color(color_to_packed16(RGBA32(255, 255, 255, 255)), 0);
	for (const char *letter = text; *letter; letter++)
	{
		if (*letter == '\n')
		{
			x = 24;
			y += 10 * size;
			if (y > 60)
				size = 1;
			continue;
		}
		graphics_draw_character(page, x, y, *letter);
		/* (in place, from its end: no pixel is written before it was read) */
		for (int i = 63; size == 2 && i >= 0; i--)
		{
			uint16_t *at = (uint16_t *)((char *)page->buffer + y * page->stride) + x;
			int row = i / 8 * (page->stride / 2), column = i % 8;
			uint32_t pixels = at[row + column] * 0x10001u;

			*(uint32_t *)&at[2 * row + 2 * column] = pixels;
			*(uint32_t *)&at[2 * row + page->stride / 2 + 2 * column] = pixels;
		}
		x += 8 * size;
	}
	display_show(page);
	for (;;)
		;
}
