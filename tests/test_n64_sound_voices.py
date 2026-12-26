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
/* (file: the bank's offset that it was read from) */
typedef struct { waveform_t wave; long file; } wav64_t;
typedef struct { int streaming_mode; } wav64_loadparms_t;

static struct { waveform_t *wave; int priority; long start; float left, right; } channels[CHANNELS];
static long feeds, bank_offset, loads, wavs;

static void audio_init(int rate, int latency) { (void)rate, (void)latency; }
static int audio_get_buffer_length(void) { return 16; }
static int audio_get_frequency(void) { return 22050; }
static int audio_can_write(void) { return 0; }
static short *audio_write_begin(void) { static short buffer[32]; return buffer; }
static void audio_write_end(void) { }
static void audio_write_silence(void) { }

static void mixer_init(int count) { assert(count <= CHANNELS); }
static void mixer_ch_set_limits(int channel, int bits, float rate, int bytes) { (void)channel, (void)bits, (void)rate, (void)bytes; }
static void mixer_ch_set_freq(int channel, float rate) { (void)channel, (void)rate; }
static void mixer_ch_set_vol(int channel, float left, float right) { channels[channel].left = left; channels[channel].right = right; }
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

	(void)fd, (void)name, (void)parms;
	wav->file = bank_offset;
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
	free(wav);
}

/* ---------- the port's (n64.h, n64_pack.h) and the cartridge's files */
#define N64_PACK_SOUND_GUARD 16
#define N64_PACK_SOUND_HEAD 264
static int n64_packs, n64_profile_zone;
static int n64_debug_flag(const char *name) { (void)name; return 0; }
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
	return offsets;
}
static FILE *rom_fopen(const char *path) { (void)path; return stdin; }
static off_t rom_lseek(off_t offset) { return bank_offset = (long)offset; }
#define fopen(path, mode) rom_fopen(path)
#define fclose(file) ((void)(file))
#define open(path, mode) 3
#define close(fd) ((void)(fd))
#define lseek(fd, offset, from) rom_lseek(offset)
#define read(fd, data, size) (-1)
'''

MAIN = r'''
/* ---------- the test */
static int failed;

/* what the mixer plays for a voice: the file asked for, looped or not */
static void heard(const char *what, long voice, int file, int loop)
{
	wav64_t *wav;

	n64_sound_poll();
	assert(voice >= 0 && n64_voice_playing(voice));
	wav = (wav64_t *)mixer_ch_playing_waveform(FIRST_VOICE + (int)(voice & 0xFF));
	if (wav->file == 1000 + file && !wav->wave.loop_len == !loop)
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
	/* (and neither was read from the cartridge again) */
	n64_sound_unload_map();
	assert(loads == 2 && wavs == 0);
	loads = 0;
}

int main(void)
{
	unsigned seed = 2463534242u;
	long voices[24], plays = 0;
	int files[24], loops[24];

	exchange("a sound after an exchange", 3, 0);
	exchange("a sound that plays once, after a loop", 3, 1);

	/* and any order of sounds, loops and stops: each voice's sound as long as it plays */
	for (int round = 0; round < 200; round++)
	{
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


@unittest.skipUnless(CC, 'no C compiler on this machine')
class SoundVoiceTests(unittest.TestCase):
    def test_the_sound_asked_for_is_the_one_that_plays(self):
        sound = re.sub(r'^#include .*$', '', SOURCE.read_text(), flags=re.M)
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'voices'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((STAND_IN, sound, MAIN)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == '__main__':
    unittest.main()
