"""Host test of the game's voices, without retail data: the port's own n64_sound.c, compiled with the host's C compiler
against a small stand-in for libdragon's mixer. A sound that is asked for must be the one that plays, and it must loop
only if a loop was asked for, whichever voice it gets and whatever the voices played before.

Run from the repository root: python -m unittest discover -s tests -p test_n64_sound_voices.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parent.parent / 'port' / 'n64' / 'src' / 'n64_sound.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STAND_IN = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <fcntl.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* ---------- libdragon's, as far as n64_sound.c uses it */
#define TICKS_PER_SECOND 46875000
#define TICKS_READ() 0ul
#define MIXER_PRIORITY_MAX 1000
#define WAV64_STREAMING_FULL 1
#define AUDIO_INIT_LATENCY_MS(x) (x)
#define debugf(...) ((void)0)
#define CHANNELS 16

typedef struct
{
	const char *name;
	int bits, channels;
	float frequency;
	int len, loop_len;
	const void *mem;
} waveform_t;
/* (file: the bank's offset that it was read from, and PACK for the pack's bank) */
typedef struct { waveform_t wave; long file; } wav64_t;
typedef struct { int streaming_mode; } wav64_loadparms_t;

static struct { waveform_t *wave; int priority; long start; float left, right; } channels[CHANNELS];
static long feeds, bank_offset, loads, wavs;

/* the map pack that is loaded: its number, 0: none. Its bank has offsets of its own */
#define PACK 100000
static int pack;

static void audio_init(int rate, int latency) { (void)rate, (void)latency; }
static int audio_get_buffer_length(void) { return 16; }
static int audio_get_frequency(void) { return 22050; }
static int audio_can_write(void) { return 0; }
static short *audio_write_begin(void) { static short buffer[32]; return buffer; }
static void audio_write_end(void) { }
static void audio_write_silence(void) { }

static void mixer_init(int count) { assert(count <= CHANNELS); }
static void mixer_ch_set_limits(int channel, int bits, float rate, int bytes) { (void)channel, (void)bits, (void)rate, (void)bytes; }
static float rates[CHANNELS], ramp_from[CHANNELS];
static void mixer_ch_set_freq(int channel, float rate) { rates[channel] = rate; }
static void mixer_ch_set_vol(int channel, float left, float right) { ramp_from[channel] = channels[channel].left; channels[channel].left = left; channels[channel].right = right; }
static inline void mixer_ch_set_vol_ramp(int channel, float left, float right, int samples) { (void)samples; mixer_ch_set_vol(channel, left, right); }
static void mixer_ch_set_priority(int channel, int priority) { channels[channel].priority = priority; }
static void mixer_ch_stop(int channel) { channels[channel].wave = NULL; }
static bool mixer_ch_playing(int channel) { return channels[channel].wave != NULL; }
static waveform_t *mixer_ch_playing_waveform(int channel) { return channels[channel].wave; }
static inline void mixer_ch_play(int channel, waveform_t *wave)
{
	channels[channel].wave = wave;
	channels[channel].priority = MIXER_PRIORITY_MAX;
	channels[channel].start = feeds;
}
static void mixer_poll(short *buffer, int length) { (void)buffer, (void)length; feeds++; }
static void mixer_try_play(void) { feeds++; }
/* a free channel, else the one of the lowest priority, the quietest, the oldest */
static int mixer_ch_alloc(int first, int count, int wanted, bool together, int priority, waveform_t *wave, int *out)
{
	int best = -1;

	(void)wanted, (void)together, (void)wave;
	for (int i = first; i < first + count; i++)
	{
		if (!channels[i].wave)
			return *out = i, 1;
		if (channels[i].priority <= priority && (best < 0 || channels[i].priority < channels[best].priority ||
			(channels[i].priority == channels[best].priority && (channels[i].left < channels[best].left ||
			(channels[i].left == channels[best].left && channels[i].start < channels[best].start)))))
			best = i;
	}
	return best < 0 ? 0 : (*out = best, 1);
}

static void wav64_play(wav64_t *wav, int channel) { mixer_ch_play(channel, &wav->wave); }
static void wav64_set_loop(wav64_t *wav, bool loop) { wav->wave.loop_len = loop ? wav->wave.len : 0; }
static int wav64_get_bitrate(wav64_t *wav) { (void)wav; return 0; }
wav64_t *wav64_loadfd(int fd, const char *name, wav64_loadparms_t *parms)
{
	wav64_t *wav = calloc(1, sizeof(*wav));

	(void)name, (void)parms;
	wav->file = bank_offset + (fd == 4 ? PACK * pack : 0);
	wav->wave.frequency = 22050;
	wav->wave.len = 1000;
	loads++, wavs++;
	return wav;
}
static wav64_t *wav64_load(const char *path, wav64_loadparms_t *parms) { (void)path; return wav64_loadfd(0, path, parms); }
static void wav64_close(wav64_t *wav)
{
	/* (a channel that still plays it would read freed memory) */
	for (int i = 0; i < CHANNELS; i++)
		assert(channels[i].wave != &wav->wave);
	wavs--;
	memset(wav, 0xDD, sizeof(*wav));
	free(wav);
}

/* ---------- the port's (n64.h, n64_pack.h) and the cartridge's files */
#define n64_packs pack
static int n64_profile_zone;
static int n64_debug_flag(const char *name) { (void)name; return 0; }
static unsigned long heap = 1 << 21;
static unsigned long n64_heap_free(void) { return heap; }
void n64_voice_stop_all(void);
void n64_sound_unload_map(void);
#define FILES 40
static void *asset_load(const char *path, int *size)
{
	unsigned long *offsets = malloc(FILES * sizeof(*offsets));

	(void)path;
	/* (the N64's long has 4 bytes) */
	*size = 4 * FILES;
	for (int i = 0; i < FILES; i++)
		offsets[i] = 1000 + i;
	/* (with a pack, every second sound is in its bank) */
	for (int i = 1; pack && i < FILES; i += 2)
		offsets[i] |= 0x80000000;
	return offsets;
}
static FILE *rom_fopen(const char *path) { (void)path; return stdin; }
static off_t rom_lseek(off_t offset) { return bank_offset = (long)offset; }
#define fopen(path, mode) rom_fopen(path)
#define fclose(file) ((void)(file))
#define open(path, mode) (strstr(path, "pack") ? 4 : 3)
#define close(fd) ((void)(fd))
#define lseek(fd, offset, from) rom_lseek(offset)
#define read(fd, data, size) (-1)
'''

MAIN = r'''
/* ---------- the test */
static int failed;

/* what the mixer plays for a voice: the file asked for, from its bank, looped or not */
static void heard(const char *what, long voice, int file, int loop)
{
	wav64_t *wav;

	n64_sound_poll();
	assert(voice >= 0 && n64_voice_playing(voice));
	wav = (wav64_t *)mixer_ch_playing_waveform(FIRST_VOICE + (int)(voice & 0xFF));
	if (wav->file == 1000 + file + (file & 1 ? PACK * pack : 0) && !wav->wave.loop_len == !loop)
		return;
	if (failed++ < 10)
		printf("FAILED %s: file %d%s was asked for, file %ld%s plays\n", what, file, loop ? ", a loop" : "",
			wav->file - 1000, wav->wave.loop_len ? ", a loop" : "");
}

static long play(int file, int loop)
{
	return n64_voice_play(file, 1.f, 0.f, 1.f, 100, loop);
}

/* A sound's file is in a voice that stopped, and the sound gets another free voice, whose own sound is asked for next */
static void exchange(const char *what, int file, int loop)
{
	enum { BEEP = 7 };
	long beep, first, second;

	n64_sound_load_map("test");
	assert(loads == KEPT_COUNT);
	loads = 0;
	beep = play(BEEP, 0);
	first = play(file, loop);
	heard("the first sound", beep, BEEP, 0);
	heard("the second sound", first, file, loop);
	n64_voice_stop(beep);
	n64_voice_stop(first);
	/* (the first free voice: the beep's) */
	second = play(file, loop);
	assert((second & 0xFF) == (beep & 0xFF) && !n64_voice_playing(first) && !n64_voice_playing(beep));
	heard(what, second, file, loop);
	n64_voice_stop(second);
	beep = play(BEEP, 0);
	heard(what, beep, BEEP, 0);
	/* (and neither was read from the cartridge again: a sound that plays once was read as the map was loaded) */
	n64_sound_unload_map();
	assert(loads == loop && wavs == 0);
	loads = 0;
}

/* As many files as are kept open, played one after another, again and again: each is read once. One file more than that:
the one given back longest ago makes room */
static void kept(int count)
{
	n64_sound_load_map("test");
	for (int round = 0; round < 5; round++)
	{
		loads = 0;
		for (int file = FILES - count; file < FILES; file++)
		{
			long voice = play(file, 0);

			heard("a file that is kept open", voice, file, 0);
			n64_voice_stop(voice);
			assert(wavs == count);
		}
		assert(loads == (round ? 0 : count < FILES / 2 ? count : FILES - count));
	}
	heard("the file given back longest ago", play(0, 0), 0, 0);
	assert(loads == 1 && wavs == count);
	loads = 0;
	n64_voice_stop_all();
	heard("the file given back last", play(FILES - 1, 0), FILES - 1, 0);
	assert(loads == 0);
	n64_sound_unload_map();
	assert(wavs == 0);
}

/* A shotgun's pellets: more sounds in one tick than there are voices. Until the mixer is fed nothing is read, and every
voice says that it plays; then only the sounds that no later one replaced are read, and the others' voices are gone */
static void pellets(void)
{
	enum { PELLETS = VOICE_COUNT + 6 };
	long voices[PELLETS];
	int playing = 0;

	assert(PELLETS + KEPT_COUNT_TIGHT <= FILES);
	heap = KEPT_TIGHT_HEAP - 1;
	n64_sound_load_map("test");
	loads = 0;
	for (int i = 0; i < PELLETS; i++)
	{
		voices[i] = play(KEPT_COUNT_TIGHT + i, 0);
		assert(voices[i] >= 0 && n64_voice_playing(voices[i]));
	}
	assert(loads == 0);
	n64_sound_poll();
	assert(loads == VOICE_COUNT);
	for (int i = 0; i < PELLETS; i++)
	{
		if (!n64_voice_playing(voices[i]))
			continue;
		heard("a pellet", voices[i], KEPT_COUNT_TIGHT + i, 0);
		playing++;
	}
	assert(playing == VOICE_COUNT && loads == VOICE_COUNT);
	/* (one that is stopped before the feed is never read) */
	n64_voice_stop_all();
	loads = 0;
	voices[0] = play(KEPT_COUNT_TIGHT, 0);
	n64_voice_stop(voices[0]);
	assert(!n64_voice_playing(voices[0]));
	n64_sound_poll();
	assert(loads == 0 && !n64_voice_playing(voices[0]));
	n64_sound_unload_map();
	assert(wavs == 0);
	heap = 1 << 21;
}

/* A voice that waits has its volume and its pitch from the start, also those set while it waits, and its channel's
volume goes there from what it was before, as it did when it began at once */
static void waits(void)
{
	long voice;
	int channel;

	n64_sound_load_map("test");
	voice = n64_voice_play(FILES - 1, .25f, 0.f, 1.f, 100, 0);
	channel = FIRST_VOICE + (int)(voice & 0xFF);
	n64_voice_set(voice, .75f, 0.f, 1.5f);
	n64_sound_poll();
	assert(channels[channel].left == .75f && channels[channel].right == .75f && rates[channel] == 22050 * 1.5f);
	n64_voice_stop(voice);
	voice = n64_voice_play(FILES - 2, .5f, 0.f, 1.f, 100, 0);
	assert(FIRST_VOICE + (int)(voice & 0xFF) == channel);
	n64_sound_poll();
	assert(channels[channel].left == .5f && ramp_from[channel] == .75f && rates[channel] == 22050);
	n64_sound_unload_map();
}

#ifdef HALO_N64_MAP_PACKS
/* The same sounds on the map of one pack, of another pack, of the first again and of the cartridge: each from the
bank that is there now */
static void packs(void)
{
	static const int order[] = {1, 2, 1, 0, 2};

	for (int i = 0; i < 5; i++)
	{
		pack = order[i];
		n64_sound_load_map("test");
		for (int file = 0; file < FILES; file++)
		{
			long voice = play(file, 0);

			heard("a sound of a map after another map's", voice, file, 0);
			n64_voice_stop(voice);
		}
		n64_sound_unload_map();
		assert(wavs == 0);
	}
	pack = 0;
}
#endif

int main(void)
{
	unsigned seed = 2463534242u;
	long voices[24], plays = 0;
	int files[24], loops[24];

	exchange("a sound after an exchange", 3, 0);
	exchange("a sound that plays once, after a loop", 3, 1);
	kept(KEPT_COUNT);
	/* (a map that leaves little memory) */
	heap = KEPT_TIGHT_HEAP - 1;
	kept(KEPT_COUNT_TIGHT);
	heap = 1 << 21;
	pellets();
	waits();
#ifdef HALO_N64_MAP_PACKS
	packs();
#endif

	/* and any order of sounds, loops and stops: each voice's sound as long as it plays */
	for (int round = 0; round < 200; round++)
	{
		int open_files = round & 1 ? KEPT_COUNT_TIGHT : KEPT_COUNT;

		heap = round & 1 ? KEPT_TIGHT_HEAP - 1 : KEPT_TIGHT_HEAP;
		n64_sound_load_map("test");
		memset(voices, -1, sizeof(voices));
		for (int n = 0; n < 1500; n++)
		{
			int i, count = 3 + round % 13;

			seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
			i = (seed >> 8) % 24;
			if (seed % 3 == 0)
			{
				files[i] = (seed >> 16) % count;
				/* (some files are played both ways) */
				loops[i] = files[i] % 4 == 0 || (seed >> 28) == 0;
				voices[i] = n64_voice_play(files[i], (seed >> 4 & 7) / 7.f, 0.f, 1.f, seed >> 9 & 3, loops[i]);
				plays += voices[i] >= 0;
			}
			else if (seed % 3 == 1)
				n64_voice_stop(voices[i]);
			else if (!mixer_ch_playing(FIRST_VOICE + i % VOICE_COUNT) ||
				!mixer_ch_playing_waveform(FIRST_VOICE + i % VOICE_COUNT)->loop_len)
				mixer_ch_stop(FIRST_VOICE + i % VOICE_COUNT); /* (it ended) */
			for (i = 0; i < 24; i++)
				if (voices[i] >= 0 && n64_voice_playing(voices[i]))
					heard("any order", voices[i], files[i], loops[i]);
			/* (a file is closed for each one opened: never more than at the load) */
			assert(wavs == open_files);
		}
		n64_sound_unload_map();
		assert(wavs == 0);
	}
	/* (many sounds were taken from a voice, not read again, or this shows nothing) */
	if (failed)
		printf("%d checks failed (%ld plays, %ld files read)\n", failed, plays, loads);
	assert(plays - loads > 10000);
	return failed != 0;
}
'''


# a fault put into n64_sound.c on purpose, each of which the test must find
FAULTS = (
    ('the file next to the right one', '\tsound.voices[slot].file = file;\n\tsound.voices[slot].loop = loop;\n}\n',
     '\tsound.voices[slot].file = file ^ 1;\n\tsound.voices[slot].loop = loop;\n}\n'),
    ('a kept file whatever its loop', 'sound.kept[place].file == file && sound.kept[place].loop == loop)', 'sound.kept[place].file == file)'),
    ('the file given back last makes room', 'sound.kept[i].given < sound.kept[place].given', 'sound.kept[i].given > sound.kept[place].given'),
    ('the closed file is kept', '\t\t\twav64_close(sound.kept[place].wav);\n', '\t\t\t;\n'),
    ('files stay open from map to map', '\t\tif (sound.kept[i].wav)\n\t\t\twav64_close(sound.kept[i].wav);\n', ''),
    ('a waiting voice is read at once', '\tif (voice_loaded(slot, file, loop) >= 0)\n', '\tif (1)\n'),
    ('a voice that was stopped is read all the same', '\t\tif (mixer_ch_playing_waveform(channel) != &waiting)\n\t\t\tcontinue;', '\t\t;'),
    ('nobody begins the waiting voices', '\tvoices_begin();\n\t/* a track done', '\t/* a track done'),
    ('the volume from before is lost', 'mixer_ch_set_vol_ramp(channel, sound.voices[i].from_left,', 'mixer_ch_set_vol_ramp(channel, 0.f,'),
)
PACK_FAULTS = (
    ("a pack's sound from the cartridge's bank", 'return place >> 31 ? sound.pack_bank : sound.bank;', 'return sound.bank;'),
)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class SoundVoiceTests(unittest.TestCase):
    def play(self, sound, *options):
        """the test's program with this n64_sound.c: what it said and its exit code"""
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'voices'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', *options, '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((STAND_IN, re.sub(r'^#include .*$', '', sound, flags=re.M), MAIN)),
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_the_sound_asked_for_is_the_one_that_plays(self):
        for options in ((), ('-DHALO_N64_MAP_PACKS',)):
            ran = self.play(SOURCE.read_text(), *options)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        source = SOURCE.read_text()
        for faults, options in ((FAULTS, ()), (PACK_FAULTS, ('-DHALO_N64_MAP_PACKS',))):
            for name, right, wrong in faults:
                with self.subTest(name):
                    self.assertEqual(source.count(right), 1)
                    self.assertNotEqual(self.play(source.replace(right, wrong), *options).returncode, 0)


if __name__ == '__main__':
    unittest.main()
