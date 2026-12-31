/*
N64_ROMFS.C

"rom:/...": the cartridge's files, a DragonFS image (libdragon's mkdfs), and
a map pack's, another one (n64_pack.h). An image's table of files stays on the
cartridge and is searched there. libdragon's
dfs_init copies the table into the heap for good, 16 bytes a file: 40 KB for
the 2,480 files of the PC cartridge, on every map.

The table is sorted by a hash of the files' names, and the hashes are spread
evenly, so that a file is about where its hash says: four reads of 16 bytes
find it (twelve would by halves; tools/n64/test_romfs.py counts them), and
one reads its name.

An open file is libdragon's own (dfs_open_file_t), made here and used by its
dfs_read, dfs_seek, dfs_tell, dfs_size and dfs_close. Directories are not
listed: nothing here does.

A map's image is read ahead. libdragon's asset loader unpacks it from reads
of 128 bytes, some 15,000 for the largest map, and each was a DMA of its own
that the loader waited for.
*/

#include <libdragon.h>
#include <system.h>
#include <errno.h>
#include <fcntl.h>
#include <malloc.h>
#include <string.h>
#include <sys/stat.h>

#include "n64.h"

/* (libdragon's rompak_internal.h) */
extern pi_addr_t rompak_search_ext(const char *ext, size_t *size);

/* (libdragon's dfs_internal.h: the image's first bytes, the table's, one
file's in it, an open file; places relative to the image. The first three
are read by DMA, so each is a whole cache line: the rest of a line on the
stack is the compiler's, and a word it keeps there brings the old line back
into the cache before the DMA has written it) */
struct dfs_root { uint32_t table_bytes, flags, table, rest; };
struct dfs_table { uint32_t count, names, rest[2]; };
struct dfs_file { uint32_t hash, name /* its length << 20, its place */, place, size; };
_Static_assert(sizeof(struct dfs_root) == 16 && sizeof(struct dfs_table) == 16 && sizeof(struct dfs_file) == 16,
	"a cache line each");
struct dfs_open_file { uint32_t size, at, address; };
struct open_file
{
	struct dfs_open_file file; /* (first: a handle is its address) */
	int ahead; /* a struct ahead_file */
};
/* two blocks of the file in memory, the even ones and the odd ones: one is
read from while the next comes in */
#define AHEAD_BLOCK 1024
struct ahead_file
{
	struct open_file open;
	uint32_t number[2]; /* the block's in the file, from 1; 0: none yet */
	uint64_t ticket[2]; /* its DMA */
	uint8_t block[2][AHEAD_BLOCK] __attribute__((aligned(16)));
};
#define DFS_ROOT 0xFFFFFFFF
/* (the longest name of a file's we ask for is 35) */
#define NAME_BYTES 96

/* the images, searched in this order; 0: none */
static struct image
{
	uint32_t address, table, names, count;
} images[N64_ROMFS_IMAGES];

/* (to: aligned to 16 bytes, room to a multiple of 16) */
static void read_rom(void *to, uint32_t from, uint32_t bytes)
{
	data_cache_hit_writeback_invalidate(to, bytes);
	dma_read(to, from, bytes);
}

int n64_romfs_mount(int number, unsigned long address)
{
	struct image *image = &images[number];
	struct dfs_root root __attribute__((aligned(16)));
	struct dfs_table table __attribute__((aligned(16)));

	image->address = 0;
	if (!address)
		return 0;
	read_rom(&root, address, sizeof(root));
	if (root.flags != DFS_ROOT)
		return 0;
	read_rom(&table, address + root.table, sizeof(table));
	image->table = address + root.table + 8;
	image->names = address + table.names;
	image->count = table.count;
	image->address = address;
	return 1;
}

static void read_file(const struct image *image, uint32_t index, struct dfs_file *file)
{
	read_rom(file, image->table + index * sizeof(*file), sizeof(*file));
}

static int is_named(const struct image *image, const struct dfs_file *file, const char *path, uint32_t length)
{
	char name[NAME_BYTES] __attribute__((aligned(16)));
	/* (from an even address: a DMA's two are both even or both odd) */
	uint32_t from = image->names + (file->name & 0xFFFFF), odd = from & 1;

	if (file->name >> 20 != length)
		return 0;
	read_rom(name, from - odd, length + odd);
	return !memcmp(name + odd, path, length);
}

static int find_in(const struct image *image, const char *path, uint32_t hash, struct dfs_file *file)
{
	uint32_t low = 0, high = image->address ? image->count : 0, below = 0, above = 0xFFFFFFFF;
	uint32_t length = strlen(path) + 1;

	if (length >= NAME_BYTES)
		return 0;
	for (int reads = 0; low < high; reads++)
	{
		/* (where the hash lies between the two known; by halves if that has
		not found it soon) */
		uint32_t at = reads < 8 ? low + (uint64_t)(hash - below) * (high - low) / ((uint64_t)(above - below) + 1) :
			(low + high) / 2;

		read_file(image, at, file);
		if (file->hash < hash)
		{
			low = at + 1;
			below = file->hash;
			continue;
		}
		if (file->hash > hash)
		{
			high = at;
			above = file->hash;
			continue;
		}
		if (is_named(image, file, path, length))
			return 1;
		/* (several names with one hash: from the first of them on) */
		while (at && (read_file(image, at - 1, file), file->hash == hash))
			at--;
		for (; at < image->count && (read_file(image, at, file), file->hash == hash); at++)
			if (is_named(image, file, path, length))
				return 1;
		return 0;
	}
	return 0;
}

/* a file's place on the cartridge (or in its memory) and its size; 0: not
there */
static uint32_t find_file(const char *path, uint32_t *size)
{
	struct dfs_file file __attribute__((aligned(16)));
	uint32_t hash = 0;

	if (*path == '/')
		path++;
	for (const char *c = path; *c; c++)
		hash = hash * 31 + *c;
	for (int i = 0; i < N64_ROMFS_IMAGES; i++)
	{
		if (!find_in(&images[i], path, hash, &file))
			continue;
		*size = file.size;
		return images[i].address + file.place;
	}
	return 0;
}

/* (the link puts it in the place of libdragon's, port.json's ldflags: that
one wants dfs_init's table) */
pi_addr_t __wrap_dfs_rom_addr(const char *path) __attribute__((used));

pi_addr_t __wrap_dfs_rom_addr(const char *path)
{
	uint32_t size;

	return find_file(path, &size);
}

/* ---------- the C library's files */

static void *file_open(char *name, int flags)
{
	struct ahead_file *file;
	uint32_t size, address, length = strlen(name);
	int ahead = length > 4 && !strcmp(name + length - 4, ".map");

	if ((flags & O_ACCMODE) != O_RDONLY)
	{
		errno = EACCES;
		return NULL;
	}
	address = find_file(name, &size);
	ahead = ahead && !(address & 1);
	if (!address || !(file = memalign(16, ahead ? sizeof(struct ahead_file) : sizeof(struct open_file))))
	{
		errno = address ? ENOMEM : ENOENT;
		return NULL;
	}
	file->open = (struct open_file){ { size, 0, address }, ahead };
	if (ahead)
		file->number[0] = file->number[1] = 0;
	/* (a handle is the physical address: dfs_open's) */
	return (void *)PhysicalAddr(file);
}

static int file_stat(void *file, struct stat *st)
{
	memset(st, 0, sizeof(*st));
	st->st_mode = S_IFREG;
	st->st_nlink = 1;
	st->st_size = dfs_size((uint32_t)file);
	return 0;
}

static int file_seek(void *file, int at, int from)
{
	if (dfs_seek((uint32_t)file, at, from) == DFS_ESUCCESS)
		return dfs_tell((uint32_t)file);
	errno = EINVAL;
	return -1;
}

static void fetch(struct ahead_file *file, uint32_t number)
{
	int slot = number & 1;
	uint32_t from = (number - 1) * AHEAD_BLOCK, left = file->open.file.size - from;

	data_cache_hit_invalidate(file->block[slot], AHEAD_BLOCK);
	file->ticket[slot] = dma_read_raw_async(file->block[slot], file->open.file.address + from,
		left < AHEAD_BLOCK ? (left + 1) & ~1 : AHEAD_BLOCK);
	file->number[slot] = number;
}

static int read_ahead(struct ahead_file *file, uint8_t *to, int size)
{
	struct dfs_open_file *f = &file->open.file;
	uint32_t left = f->size - f->at;
	int got = 0;

	if (size > 0 && (uint32_t)size < left)
		left = size;
	while (left && size > 0)
	{
		uint32_t number = f->at / AHEAD_BLOCK + 1, in = f->at % AHEAD_BLOCK, count = AHEAD_BLOCK - in;
		int slot = number & 1;

		if (count > left)
			count = left;
		if (file->number[slot] != number)
			fetch(file, number);
		if (file->number[!slot] != number + 1 && number * AHEAD_BLOCK < f->size)
			fetch(file, number + 1);
		dma_wait_finished(file->ticket[slot]);
		memcpy(to + got, file->block[slot] + in, count);
		f->at += count;
		got += count;
		left -= count;
	}
	return got;
}

static int file_read(void *file, uint8_t *to, int size)
{
	struct open_file *open = VirtualCachedAddr(file);
	int got;

	if (open->ahead)
		return read_ahead((struct ahead_file *)open, to, size);
	got = dfs_read(to, 1, size, (uint32_t)file);
	if (got >= 0)
		return got;
	errno = EINVAL;
	return -1;
}

static int file_close(void *file)
{
	/* (none comes in any more, where the next block of the heap will be) */
	if (((struct open_file *)VirtualCachedAddr(file))->ahead)
		dma_wait();
	return dfs_close((uint32_t)file) == DFS_ESUCCESS ? 0 : -1;
}

static int file_control(void *file, unsigned long command, void *argument)
{
	if (command == IODFS_GET_ROM_BASE)
	{
		*(pi_addr_t *)argument = ((struct dfs_open_file *)VirtualCachedAddr(file))->address;
		return 0;
	}
	errno = ENOTTY;
	return -1;
}

void n64_romfs_start(void)
{
	static filesystem_t files = {
		.open = file_open, .fstat = file_stat, .lseek = file_seek, .read = file_read, .close = file_close,
		.ioctl = file_control,
	};
	uint8_t bytes[16] __attribute__((aligned(16)));
	uint32_t word = io_read(0x10000000);

	/* (dfs_init's own question: a read of three bytes writes three) */
	memset(bytes, 0xFF, sizeof(bytes));
	read_rom(bytes, 0x10000000, 3);
	assertf(bytes[0] == word >> 24 && bytes[1] == (word >> 16 & 0xFF) && bytes[2] == (word >> 8 & 0xFF) && bytes[3] == 0xFF,
		"This emulator is not accurate enough for this ROM:\nits cartridge DMA writes other bytes than an N64's");
	n64_romfs_mount(N64_ROMFS_CARTRIDGE, rompak_search_ext(".dfs", NULL));
	attach_filesystem("rom:/", &files);
}
