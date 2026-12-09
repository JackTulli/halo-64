/*
 * Code that runs at boot, in the menus, at a map's load or on the crash
 * screen, not in a game's frames, kept apart from the code that does:
 * port/n64/halo64.ld places it with the cold code, so that a change here
 * moves nothing of a game's frames in the caches.
 */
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
