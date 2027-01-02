/*
N64_MODULE.C

A module: code and data in the ROM, loaded into the heap while they are
wanted and given back after (the live score's, rom:/score.dso:
port/n64/game/n64_live_score_stub.c). The file is libdragon's DSO format (its
n64dso tool: tools/n64_build.py), loaded with the part of libdragon's
dlopen (its src/dlfcn.c) that this program's modules need. dlopen itself,
linked in, keeps about 6 KB of the program in memory at all times; it
also keeps a list of modules, runs constructors, registers unwind tables
and names the module in backtraces, none of which a module here needs.

The file: its header, then the module's resident part (the module's header,
its symbols and their names, its image), then the part needed only while it
is linked (its imports' names, its relocations); both stored as they are
(n64dso -c 0). dlopen keeps the whole resident part; nothing here reads the
part before the image once the module is linked (0.8 to 3 KB of each module),
so only the image stays. Each import is found by its name in the program's
symbols (n64dso-msym: the ROM's ".msym", sorted by name), read in and given
back before the relocations, which are read from the file a block at a time
into a buffer on the stack: a load holds only the module's symbols, its
imports' names and the program's symbols besides the module itself.
*/

#include <libdragon.h>
#include <fcntl.h>
#include <malloc.h>
#include <string.h>
#include <unistd.h>

#include "n64.h"

/* (libdragon's rompak_internal.h) */
extern pi_addr_t rompak_search_ext(const char *ext, size_t *size);

#define DSO_MAGIC 0x44534F31 /* "DSO1" */
#define MSYM_MAGIC 0x4D53594D /* "MSYM" */

struct dso_header
{
	uint32_t magic;
	uint32_t resident_offset, resident_size;
	uint32_t link_offset, link_size;
};

/* a symbol: its name (an offset from the resident part's start; an
import's, from the link part's), its value, its flags and size */
struct dso_symbol
{
	uint32_t name, value, info;
};
#define DSO_WEAK 0x80000000 /* an import that may be missing */
#define DSO_ABSOLUTE 0x40000000 /* a value not in the image */

/* a relocation: the word's offset in the image; its type (the top 8 bits)
and its symbol's index (the rest) */
struct dso_relocation
{
	uint32_t offset, info;
};
enum { RELOC_NONE = 0, RELOC_32 = 2, RELOC_26 = 4, RELOC_HI16 = 5, RELOC_LO16 = 6 };

/* the resident part's start (libdragon's dso_module_t): offsets from it,
the relocations' from the link part's; the image is its end */
struct dso_module
{
	uint32_t prev, next, ref_count, source, filename;
	uint32_t symbols, symbol_count, import_count;
	uint32_t relocations, relocation_count;
	uint32_t image, image_size;
	uint32_t unwind[6], debug_symbols, mode;
};

/* a symbol by name in a table sorted by name (names: where the names'
offsets start) */
static __attribute__((noinline)) const struct dso_symbol *find(const struct dso_symbol *symbols, uint32_t count, const char *names, const char *name)
{
	uint32_t low = 0, high = count;

	while (low < high)
	{
		uint32_t middle = (low + high) / 2;
		int order = strcmp(name, names + symbols[middle].name);

		if (!order)
			return &symbols[middle];
		if (order < 0)
			high = middle;
		else
			low = middle + 1;
	}
	return NULL;
}

/* where the program's symbols are in the ROM (its ".msym"), their table's
bytes and count; 0 without them */
static pi_addr_t program_symbols_find(uint32_t *size, uint32_t *count)
{
	/* (a data cache line of its own: the DMA writes it) */
	static struct
	{
		uint32_t magic, size, count, unused;
	} header __attribute__((aligned(16)));
	pi_addr_t rom = rompak_search_ext(".msym", NULL);

	*size = 0;
	if (!rom)
		return 0;
	data_cache_hit_writeback_invalidate(&header, sizeof(header));
	dma_read_raw_async(&header, rom, 12);
	dma_wait();
	if (header.magic != MSYM_MAGIC || !header.size)
		return 0;
	*size = header.size;
	*count = header.count;
	return rom;
}

/* the program's symbols, the names' offsets from the table's start; NULL
without them */
static struct dso_symbol *program_symbols(uint32_t *count)
{
	uint32_t size;
	pi_addr_t rom = program_symbols_find(&size, count);
	struct dso_symbol *table;

	if (!rom)
		return NULL;
	table = memalign(16, (size + 15) & ~15);
	if (!table)
		return NULL;
	data_cache_hit_writeback_invalidate(table, size);
	dma_read_raw_async(table, rom + 12, size);
	dma_wait();
	return table;
}

/* the module's symbols (front: the resident part before its image) given
their values: an import's from the program's (names: the link part's start,
its imports' names), the rest in the image */
static int link_symbols(uint8_t *front, uint8_t *image, const uint8_t *names, const struct dso_symbol *program,
	uint32_t program_count)
{
	struct dso_module *module = (struct dso_module *)front;
	struct dso_symbol *symbols = (struct dso_symbol *)(front + module->symbols);
	const struct dso_symbol *found;

	/* (symbol 0: the image's start, which the image's own relocations use) */
	for (uint32_t i = 0; i < module->symbol_count; i++)
	{
		struct dso_symbol *symbol = &symbols[i];

		if (i >= 1 && i <= module->import_count)
		{
			const char *import = (const char *)names + symbol->name;

			found = find(program, program_count, (const char *)program, import);
			if (found)
				symbol->value = found->value;
			else if (!(symbol->info & DSO_WEAK))
			{
				debugf("module: %s not in the program\n", import);
				return 0;
			}
		}
		else if (!(symbol->info & DSO_ABSOLUTE))
			symbol->value += (uint32_t)image;
	}
	return 1;
}

/* relocations read and applied a block at a time */
#define RELOCATION_BLOCK 64

/* relocation i of a module's, read from its file (at: where they start) */
static int read_relocation(int file, uint32_t at, uint32_t i, struct dso_relocation *relocation)
{
	off_t offset = (off_t)(at + i * sizeof(*relocation));

	return lseek(file, offset, SEEK_SET) == offset && read(file, relocation, sizeof(*relocation)) == (ssize_t)sizeof(*relocation);
}

/* the module's relocations applied (read from its file, at: where they
start in it), the caches made to see it; its export name's value */
static int link_relocations(uint8_t *front, uint8_t *image, int file, uint32_t at, const char *name, void **address)
{
	struct dso_module *module = (struct dso_module *)front;
	struct dso_symbol *symbols = (struct dso_symbol *)(front + module->symbols);
	struct dso_relocation block[RELOCATION_BLOCK];
	uint32_t first = 0, count = 0;
	const struct dso_symbol *found;

	for (uint32_t i = 0; i < module->relocation_count; i++)
	{
		const struct dso_relocation *relocation;
		uint32_t *target, value;

		if (i >= first + count)
		{
			first = i;
			count = module->relocation_count - i < RELOCATION_BLOCK ? module->relocation_count - i : RELOCATION_BLOCK;
			if (lseek(file, (off_t)(at + first * sizeof(block[0])), SEEK_SET) != (off_t)(at + first * sizeof(block[0])) ||
				read(file, block, count * sizeof(block[0])) != (ssize_t)(count * sizeof(block[0])))
			{
				return 0;
			}
		}
		relocation = &block[i - first];
		/* (a C module's words are aligned) */
		target = (uint32_t *)(image + relocation->offset);
		value = symbols[relocation->info & 0xFFFFFF].value;
		switch (relocation->info >> 24)
		{
		case RELOC_NONE:
			break;
		case RELOC_32:
			*target += value;
			break;
		case RELOC_26:
			*target = (*target & 0xFC000000) | ((((*target & 0x3FFFFFF) << 2) + value) & 0xFFFFFFC) >> 2;
			break;
		case RELOC_HI16:
		{
			/* (the address from its %lo pair, the next LO16: in the block,
			or read on from the file) */
			struct dso_relocation low;
			uint32_t j, sum;

			for (j = i + 1; j < module->relocation_count; j++)
			{
				if (j < first + count)
					low = block[j - first];
				else if (!read_relocation(file, at, j, &low))
					return 0;
				if (low.info >> 24 == RELOC_LO16)
					break;
			}
			if (j == module->relocation_count)
				return 0;
			sum = (*target << 16) + (int16_t)(*(uint32_t *)(image + low.offset) & 0xFFFF) + value;
			*target = (*target & 0xFFFF0000) | ((sum + 0x8000) >> 16);
			break;
		}
		case RELOC_LO16:
			*target = (*target & 0xFFFF0000) | ((*target + value) & 0xFFFF);
			break;
		default:
			/* (a module built with -G0 has no GP-relative ones) */
			return 0;
		}
	}
	data_cache_hit_writeback_invalidate(image, module->image_size);
	inst_cache_hit_invalidate(image, module->image_size);
	/* (the exports: after the imports, sorted by name) */
	found = find(symbols + module->import_count + 1, module->symbol_count - module->import_count - 1, (const char *)front, name);
	if (!found)
		return 0;
	*address = (void *)found->value;
	return 1;
}

/* (the image given a home of the caller's, n64_module_load_into: no
heap for it, and not given back by n64_module_free) */
static void *module_home;

/* (n64_module_load_spare: only into room the heap has; n64_module_load_end:
and at its end, n64_heap_end_take) */
static int spare_only, at_end;

void *n64_module_load(const char *path, const char *name, unsigned long margin, void **address)
{
	return n64_module_load_into(path, name, margin, address, NULL, 0, NULL);
}

void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	void *module;

	spare_only = 1;
	module = n64_module_load_into(path, name, margin, address, NULL, 0, NULL);
	spare_only = 0;
	return module;
}

void *n64_module_load_end(const char *path, const char *name, unsigned long margin, void **address)
{
	void *module;

	at_end = 1;
	module = n64_module_load_spare(path, name, margin, address);
	at_end = 0;
	return module;
}

/* as n64_module_load, with the image put at home (aligned 32, size bytes)
where it fits, so that it takes no heap: then only the link's temporaries
(its imports' names, the program's symbols, and the module's own symbols where
home has no room for them behind the image) come from the heap, the margin left
besides them. *resident (if given): the bytes that stay, the image's */
void *n64_module_load_into(const char *path, const char *name, unsigned long margin, void **address, void *home,
	unsigned long size, unsigned long *resident)
{
	struct dso_header header;
	struct dso_module head;
	uint8_t *image = NULL, *front, *names = NULL, *behind = NULL;
	struct dso_symbol *program = NULL;
	uint32_t program_count = 0, program_size = 0;
	int file = open(path, O_RDONLY), linked = 0;

	*address = NULL;
	if (file < 0)
		return NULL;
	if (read(file, &header, sizeof(header)) != (ssize_t)sizeof(header) || header.magic != DSO_MAGIC)
	{
		close(file);
		return NULL;
	}
	/* (its own header, at the resident part's start: where its relocations
	start in the link part, after its imports' names) */
	if (lseek(file, header.resident_offset, SEEK_SET) != (off_t)header.resident_offset ||
		read(file, &head, sizeof(head)) != (ssize_t)sizeof(head) || head.relocations > header.link_size ||
		head.image < sizeof(head) || head.image > header.resident_size ||
		head.image_size != header.resident_size - head.image)
	{
		close(file);
		return NULL;
	}
	(void)program_symbols_find(&program_size, &program_count);
	/* (room for it that leaves the margin free once it is linked; while it
	links, the margin holds its symbols, its imports' names and the program's
	symbols) */
	if (resident)
		*resident = head.image_size;
	if (home && (head.image_size > size || ((uintptr_t)home & 31)))
		home = NULL;
	/* (a home with room for the whole resident part: as much from the heap as
	if all of it stayed there) */
	unsigned long after = (head.image_size + 7) & ~7UL;

	if (home && after <= size && head.image <= size - after)
		behind = (uint8_t *)home + after;
	unsigned long temporaries = (behind ? 0 : head.image) + head.relocations + ((program_size + 15) & ~15) + 4096,
		need = home ? temporaries : head.image_size,
		spare = home ? margin : margin > temporaries ? margin : temporaries;

	if (at_end)
		image = n64_heap_free() < need + spare ? NULL : n64_heap_end_take(need);
	if (at_end ? !image : spare_only ? n64_heap_free() < need + spare || !n64_heap_has(need) :
		!n64_render_room_leaving(need, spare))
	{
		debugf("module: %s: %lu + %lu KB wanted, %lu KB free\n", path, need / 1024, spare / 1024,
			n64_heap_free() / 1024);
		close(file);
		return NULL;
	}
	/* (the image first, below the rest, which is given back; at the alignment
	n64dso gives it in the file, the module's segment's: 32 at most) */
	image = home ? home : image ? image : memalign(32, head.image_size);
	front = behind ? behind : image ? malloc(head.image) : NULL;
	if (front && (names = malloc(head.relocations + 1)) &&
		lseek(file, header.resident_offset, SEEK_SET) == (off_t)header.resident_offset &&
		read(file, front, head.image) == (ssize_t)head.image &&
		read(file, image, head.image_size) == (ssize_t)head.image_size &&
		lseek(file, header.link_offset, SEEK_SET) == (off_t)header.link_offset &&
		read(file, names, head.relocations) == (ssize_t)head.relocations &&
		(program = program_symbols(&program_count)))
		linked = link_symbols(front, image, names, program, program_count);
	free(program);
	free(names);
	/* (its imports found: the relocations, a block at a time) */
	if (linked)
		linked = link_relocations(front, image, file, header.link_offset + head.relocations, name, address);
	if (!behind)
		free(front);
	close(file);
	if (!linked)
	{
		if (at_end)
			n64_heap_end_give();
		else if (image != home)
			free(image);
		*address = NULL;
		return NULL;
	}
	/* (only a module given a home has one: another's load leaves it) */
	if (home)
		module_home = home;
	return image;
}

void n64_module_forget(void *module)
{
	if (module && module == module_home)
		module_home = NULL;
}

void n64_module_free(void *module)
{
	if (module && module != module_home)
		free(module);
	if (module == module_home)
		module_home = NULL;
}
