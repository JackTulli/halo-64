/*
N64_SOUND.C

Sound on the N64: libdragon's audio and mixer at 22 kHz (11 kHz with
Settings: SOUND QUALITY CRUNCHY, set at start-up).

The main menu's music (Halo's title1 looping sound, tools/n64/music.py):
its start ("in", the monks) once, then one of its three loop versions after
another, chosen at random as Halo's looping sounds do, each streamed from
the cartridge (rom:/music/title_in.wav64, title_loop0..2.wav64), on the
stereo pair of channels 0-1.

The game's sounds (port/n64/game/n64_sound_game.c) play on voices, the
mixer channels after the music's: each a mono VADPCM file of the
cartridge's one sound bank (rom:/snd/sounds.bank, tools/n64/soundbank.py)
streamed from its offset there, the map's table of offsets
(rom:/snd/<map>.ofs) giving each file of the map's sound list. A new sound
takes a free voice or steals the one the mixer finds cheapest of no higher
priority (mixer_ch_alloc: lower priority, quieter, older).

The mixer is fed at the end of every frame (n64_sound_poll, from
n64_render_frame_end) and between the game's ticks and views, in the menu
and in games alike; with nothing playing it plays silence. A game's load
(its map's read and its level's setup) feeds it nothing for seconds: the
output ends on silence before it and starts again from silence after it
(sound_end_on_silence).
*/

#include <libdragon.h>
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "n64.h"
#ifdef HALO_N64_MAP_PACKS
#include "n64_pack.h"
#endif

#define SOUND_RATE 22050
/* SOUND QUALITY CRUNCHY's (n64_sound_set_crunchy) */
#define CRUNCHY_RATE 11025
/* the mixer's volume ramp (libdragon's MIXER_DECLICK_SAMPLES) */
#define VOLUME_RAMP_SAMPLES 128
/* the music: a stereo pair */
#define MUSIC_CHANNEL 0
#define LOOP_VERSIONS 3
/* the game's voices */
#define FIRST_VOICE 2
#define VOICE_COUNT 12
/* the bank's files kept open, with the voices' own (file_exchange): some 380
bytes each; fewer on a map that leaves less memory than this */
#define KEPT_COUNT 32
#define KEPT_COUNT_TIGHT 16
#define KEPT_TIGHT_HEAP (512 * 1024)
/* a voice's highest pitch (its buffer is sized for it) */
#define MAXIMUM_PITCH 2.0f
/* a round's sounds fading in after its hold (n64_sound_hold) */
#define HOLD_FADE_MS 40

/* libdragon's (audio/wav64_internal.h): a wav64 file read from where an
open file is (the bank's offset) */
wav64_t *wav64_loadfd(int fd, const char *debug_file_name, wav64_loadparms_t *parms);

static struct
{
	int ready;
	/* a game's load begun: its first feed starts on silence
	(sound_end_on_silence) */
	int restart;
	/* SOUND QUALITY: mixed at CRUNCHY_RATE (set before the sound is made) */
	int crunchy;
	/* the music: playing at all, past its start, the track streaming */
	int music_on;
	int looping;
	wav64_t *track;
	unsigned long random;
	int last_version;
	/* the map's sounds: the bank (a file descriptor, or -1), each list
	file's offset in it */
	int bank;
#ifdef HALO_N64_MAP_PACKS
	/* the loaded map pack's own bank (snd/pack.bank, n64_pack.h), or -1: a
	file with the top bit in its offset is in that one */
	int pack_bank;
#endif
	unsigned long *offsets;
	int file_count;
	/* its voices silent: bit 0 the game paused (n64_sound_pause), bit 1 a
	round's start (n64_sound_hold) */
	int paused;
	/* the output samples still to fade in after a round's hold */
	int fade;
	struct
	{
		wav64_t *wav;
		unsigned short generation;
		/* as last set */
		float volume, pan, pitch;
		/* the bank's file its wav is, and looped or not (n64_voice_play) */
		int file, loop;
		/* the channel's volume as last set */
		float left, right;
		/* started, not read yet (voices_begin): its file and loop, and the
		channel's volume before it */
		int waits, next_file, next_loop, priority;
		float from_left, from_right;
	} voices[VOICE_COUNT];
	/* the open files that no voice has: when each was given back (kept_clock) */
	struct
	{
		wav64_t *wav;
		int file, loop;
		unsigned long given;
	} kept[KEPT_COUNT];
	unsigned long kept_clock;
	/* how many voices were started, stolen (statistics); the CPU's time
feeding the mixer, starting voices (counter ticks) */
	unsigned long started, stolen, refused;
	unsigned long poll_ticks, play_ticks, close_ticks;
	/* the output's loudest sample and its power since the last report
	("debug_sound_level") */
	int peak;
	unsigned long long level_sum, level_samples;
} sound;

void n64_sound_set_crunchy(int crunchy)
{
	sound.crunchy = crunchy;
}

int n64_sound_crunchy(void)
{
	return sound.crunchy;
}

void n64_sound_initialize(void)
{
	if (sound.ready)
		return;
	/* (the latency covers the longest gap between feeds: a slow 4-player
	frame is fed between its ticks and views) */
	audio_init(sound.crunchy ? CRUNCHY_RATE : SOUND_RATE, AUDIO_INIT_LATENCY_MS(150));
	mixer_init(FIRST_VOICE + VOICE_COUNT);
	for (int i = 0; i < VOICE_COUNT; i++)
	{
		mixer_ch_set_limits(FIRST_VOICE + i, 16, SOUND_RATE * MAXIMUM_PITCH, 0);
		/* (mixer_init's) */
		sound.voices[i].left = sound.voices[i].right = 1.0f;
	}
	/* (at CRUNCHY_RATE the mixer steps through each 22,050 Hz sample at its
	rate x pitch over the output's: the same pitch and length. A voice's
	limit is its highest rate as ever; the music's pair, whose limit is the
	output's rate if not set, gets its tracks' own) */
	if (sound.crunchy)
		for (int i = 0; i < FIRST_VOICE; i++)
			mixer_ch_set_limits(MUSIC_CHANNEL + i, 16, SOUND_RATE, 0);
	sound.random = TICKS_READ();
	sound.bank = -1;
#ifdef HALO_N64_MAP_PACKS
	sound.pack_bank = -1;
#endif
	sound.ready = 1;
}

/* What the sound keeps for good, made at boot (n64_main.c): the mixer
gives a channel its ring (a 4.6 KB VADPCM buffer it streams through) the
first time it plays and keeps it, and the bank's file stays open. Made with
a game's first sounds and the title's first music they stayed wherever the
heap had room then -- in the middle of the memory the menu and the next
level wanted (a "debug_heap_dump" cycle found them). A sound of the bank is
started and stopped on each voice's channel, and the title's music on its
own, so that the rings are made now, at the heap's bottom */
void n64_sound_reserve(void)
{
	wav64_t *wav;

	n64_sound_initialize();
	if (sound.bank < 0)
		sound.bank = open("rom:/snd/sounds.bank", O_RDONLY);
	if (sound.bank >= 0)
	{
		lseek(sound.bank, 0, SEEK_SET);
		wav = wav64_loadfd(sound.bank, "sfx", &(wav64_loadparms_t){ .streaming_mode = WAV64_STREAMING_FULL });
		if (wav)
		{
			for (int i = 0; i < VOICE_COUNT; i++)
			{
				wav64_play(wav, FIRST_VOICE + i);
				mixer_ch_stop(FIRST_VOICE + i);
			}
			wav64_close(wav);
		}
	}
	wav = wav64_load("rom:/music/title_in.wav64", &(wav64_loadparms_t){ .streaming_mode = WAV64_STREAMING_FULL });
	if (wav)
	{
		wav64_play(wav, MUSIC_CHANNEL);
		mixer_ch_stop(MUSIC_CHANNEL);
		wav64_close(wav);
	}
}

static void music_play(const char *path)
{
	if (sound.track)
	{
		mixer_ch_stop(MUSIC_CHANNEL);
		wav64_close(sound.track);
		sound.track = NULL;
	}
	sound.track = wav64_load(path, &(wav64_loadparms_t){ .streaming_mode = WAV64_STREAMING_FULL });
	if (!sound.track)
	{
		debugf("n64: no music %s\n", path);
		return;
	}
	mixer_ch_set_vol(MUSIC_CHANNEL, 0.8f, 0.8f);
	wav64_play(sound.track, MUSIC_CHANNEL);
	debugf("n64: music %s, %d kbit/s\n", path, wav64_get_bitrate(sound.track) / 1000);
}

/* the title music, from its start (nothing if it is already playing) */
void n64_music_start(void)
{
	n64_sound_initialize();
	if (sound.music_on)
		return;
	/* (the loops' order: the sound is made at boot, at much the same tick
	each time) */
	sound.random ^= TICKS_READ();
	sound.music_on = 1;
	sound.looping = 0;
	sound.last_version = -1;
	music_play("rom:/music/title_in.wav64");
}

static void voices_begin(void);

/* Before a game's load (n64_music_stop, as the game starts): the output
ends on silence, what the mixer gives faded out over one buffer, then a
buffer of silence. The load feeds the mixer nothing for seconds, and the
audio interface runs dry at the end of what was queued; it used to run dry
on a sample of the music's waveform, which a low thump seconds into the
load, outside the emulator, followed (n64_sound_poll, after the load).
What the interface outputs while dry is not documented: ending on silence
makes it silence for each of its likely ways (the last sample held, zero,
the last buffer again) */
static void sound_end_on_silence(void)
{
	int length = audio_get_buffer_length();
	short *buffer = audio_write_begin();

	voices_begin();
	mixer_poll(buffer, length);
	for (int i = 0; i < length; i++)
	{
		int gain = (length - 1 - i) * 32768 / length;

		buffer[2 * i] = (short)(buffer[2 * i] * gain >> 15);
		buffer[2 * i + 1] = (short)(buffer[2 * i + 1] * gain >> 15);
	}
	audio_write_end();
	audio_write_silence();
	sound.restart = 1;
}

/* (as a game starts, just before its load) */
void n64_music_stop(void)
{
	if (!sound.music_on)
		return;
	sound.music_on = 0;
	sound_end_on_silence();
	if (sound.track)
	{
		mixer_ch_stop(MUSIC_CHANNEL);
		wav64_close(sound.track);
		sound.track = NULL;
	}
}

/* A round's first output after its hold (n64_sound_hold): mixed here at
once, so that it is done before it is queued, and faded in from silence to
full over HOLD_FADE_MS. The whole output, not each voice: only the held
voices are heard then, and libdragon's gain ramps (a voice's own fade)
would add about 2.5 KB of code */
static void sound_fade_in(void)
{
	int length = audio_get_buffer_length(), total = audio_get_frequency() * HOLD_FADE_MS / 1000;

	while (sound.fade > 0 && audio_can_write())
	{
		short *buffer = audio_write_begin();

		mixer_poll(buffer, length);
		for (int i = 0; i < length && sound.fade > 0; i++, sound.fade--)
		{
			int gain = (total - sound.fade) * 32768 / total;

			buffer[2 * i] = (short)(buffer[2 * i] * gain >> 15);
			buffer[2 * i + 1] = (short)(buffer[2 * i + 1] * gain >> 15);
		}
		audio_write_end();
	}
}

void n64_sound_poll(void)
{
	if (!sound.ready)
		return;
	voices_begin();
	/* a track done: the next loop version (a random one, not the one just
	played) */
	if (sound.music_on && !mixer_ch_playing(MUSIC_CHANNEL))
	{
		char path[48];
		int version;

		do
		{
			sound.random = sound.random * 1664525UL + 1013904223UL;
			version = (int)((sound.random >> 16) % LOOP_VERSIONS);
		} while (version == sound.last_version);
		sound.last_version = version;
		snprintf(path, sizeof(path), "rom:/music/title_loop%d.wav64", version);
		sound.looping = 1;
		music_play(path);
	}
	unsigned long start = TICKS_READ();
	int zone = n64_profile_zone;
	/* (port.json flags "profile profile_zone profile_sound": the mixer's
	time sampled) */
	if (n64_debug_flag("profile_sound"))
		n64_profile_zone = 1;
	/* The first feed after a game's load (where the thump was heard): the
	output starts again from silence. In the emulator (ares) that feed
	brought three things. The audio interface, run dry, starts on a buffer
	as soon as it is queued, and mixer_try_play queues each one before the
	RSP has mixed it: the interface played the buffer's old samples, the
	menu's music from a turn of the ring back, until the mix landed (17-25
	samples). The mix's first 128 samples held every sound started in the
	load (up to 12 voices) at the volume its channel had in the last game,
	through the mixer's volume ramp: the mixer's clock does not move in a
	load, so the ramp ran there (peaks of 6,100-13,700 of 32,767, also where
	a round's start holds its sounds silent). And the output stepped from
	the music's last sample.
	Now those 128 samples are mixed and dropped (into the first buffer,
	then cleared) and every free buffer is filled with silence before the
	mixer's: the buffers the mixer fills next have played silence */
	if (sound.restart)
	{
		short *buffer = audio_write_begin();

		sound.restart = 0;
		mixer_poll(buffer, VOLUME_RAMP_SAMPLES);
		memset(buffer, 0, audio_get_buffer_length() * 2 * sizeof(short));
		audio_write_end();
		while (audio_can_write())
			audio_write_silence();
	}
	if (n64_debug_flag("debug_sound_level"))
	{
		/* (measuring: mixed here, synchronously, and the output's loudest
		sample kept) */
		while (audio_can_write())
		{
			short *buffer = audio_write_begin();
			int length = audio_get_buffer_length() * 2;

			mixer_poll(buffer, audio_get_buffer_length());
			for (int i = 0; i < length; i++)
			{
				int level = buffer[i] < 0 ? -buffer[i] : buffer[i];

				if (level > sound.peak)
					sound.peak = level;
				sound.level_sum += (unsigned long long)(level * level);
			}
			sound.level_samples += length;
			audio_write_end();
		}
	}
	else
	{
		if (sound.fade)
			sound_fade_in();
		/* (and on only when the fade is queued: a buffer freed meanwhile
		would take unfaded output before it) */
		if (!sound.fade)
			mixer_try_play();
	}
	n64_profile_zone = zone;
	sound.poll_ticks += TICKS_READ() - start;
}


/* ---------- the game's sounds */

static wav64_t *file_open(int file, int loop);

int n64_sound_load_map(const char *map_name)
{
	char path[64];
	int size = 0;

	n64_sound_initialize();
	n64_sound_unload_map();
	/* (port.json flag "debug_no_sound": none, to measure what sound
	costs) */
	if (n64_debug_flag("debug_no_sound"))
		return 0;
	snprintf(path, sizeof(path), "rom:/snd/%s.ofs", map_name);
	FILE *test = fopen(path, "rb");
	if (!test)
	{
		debugf("n64: no sounds for %s\n", map_name);
		return 0;
	}
	fclose(test);
	sound.offsets = asset_load(path, &size);
	sound.file_count = size / 4;
	if (sound.bank < 0)
		sound.bank = open("rom:/snd/sounds.bank", O_RDONLY);
	if (sound.bank < 0)
	{
		debugf("n64: no sound bank\n");
		free(sound.offsets);
		sound.offsets = NULL;
		sound.file_count = 0;
		return 0;
	}
#ifdef HALO_N64_MAP_PACKS
	if (n64_packs)
		sound.pack_bank = open("rom:/snd/pack.bank", O_RDONLY);
#endif
	/* (any files: their blocks, nearly all of one size, are made now, below what
	the game loads later, and for each file opened later another is closed:
	it can take that one's block) */
	int count = n64_heap_free() < KEPT_TIGHT_HEAP ? KEPT_COUNT_TIGHT : KEPT_COUNT;
	for (int i = 0; i < count && i < sound.file_count; i++)
	{
		sound.kept[i].wav = file_open(i, 0);
		sound.kept[i].file = i;
		sound.kept[i].loop = 0;
		sound.kept[i].given = 0;
	}
	debugf("n64: %d sounds for %s\n", sound.file_count, map_name);
	return 1;
}

void n64_sound_unload_map(void)
{
	n64_voice_stop_all();
	for (int i = 0; i < VOICE_COUNT; i++)
	{
		if (sound.voices[i].wav)
		{
			wav64_close(sound.voices[i].wav);
			sound.voices[i].wav = NULL;
		}
	}
	for (int i = 0; i < KEPT_COUNT; i++)
	{
		if (sound.kept[i].wav)
			wav64_close(sound.kept[i].wav);
		sound.kept[i].wav = NULL;
	}
	free(sound.offsets);
	sound.offsets = NULL;
	sound.file_count = 0;
#ifdef HALO_N64_MAP_PACKS
	if (sound.pack_bank >= 0)
		close(sound.pack_bank);
	sound.pack_bank = -1;
#endif
}

#ifdef HALO_N64_MAP_PACKS
/* the bank that a place in the map's table is in, or -1: the cartridge's, or
(the top bit) the pack's */
static int bank_of(unsigned long place)
{
	return place >> 31 ? sound.pack_bank : sound.bank;
}
#endif

static int voice_slot(long voice)
{
	int slot = (int)(voice & 0xFF);

	if (voice < 0 || slot >= VOICE_COUNT || sound.voices[slot].generation != (unsigned short)(voice >> 8) ||
		(!sound.voices[slot].wav && !sound.voices[slot].waits))
		return -1;
	return slot;
}

static void voice_volume(int slot, float volume, float pan)
{
	/* pan -1 (left) to 1 (right): the far side keeps some of it */
	float left = volume, right = volume;

	if (pan > 0.0f)
		left *= 1.0f - 0.7f * (pan > 1.0f ? 1.0f : pan);
	else if (pan < 0.0f)
		right *= 1.0f + 0.7f * (pan < -1.0f ? -1.0f : pan);
	if (sound.paused)
		left = right = 0.0f;
	sound.voices[slot].left = left;
	sound.voices[slot].right = right;
	mixer_ch_set_vol(FIRST_VOICE + slot, left, right);
}

static void voice_pitch(int slot, float pitch)
{
	wav64_t *wav = sound.voices[slot].wav;

	if (sound.voices[slot].waits)
		return; /* (set as it begins: voices_begin) */
	if (pitch > MAXIMUM_PITCH)
		pitch = MAXIMUM_PITCH;
	if (pitch < 0.25f)
		pitch = 0.25f;
	mixer_ch_set_freq(FIRST_VOICE + slot, wav->wave.frequency * pitch);
}

/* the voice that has the file loaded and does not play it, slot itself
first; -1: none */
static int voice_loaded(int slot, int file, int loop)
{
	int reuse = -1;

	for (int i = 0; i < VOICE_COUNT; i++)
	{
		if (sound.voices[i].wav && sound.voices[i].file == file && sound.voices[i].loop == loop &&
			(i == slot || !mixer_ch_playing(FIRST_VOICE + i)))
		{
			reuse = i;
			if (i == slot)
				break;
		}
	}
	return reuse;
}

/* a file of the map's list, from its bank; NULL: it cannot be read */
static wav64_t *file_open(int file, int loop)
{
	wav64_t *wav;
#ifdef HALO_N64_MAP_PACKS
	int bank = bank_of(sound.offsets[file]);

	if (bank < 0)
		return NULL;
	lseek(bank, (off_t)(sound.offsets[file] & 0x7FFFFFFF), SEEK_SET);
#else
	int bank = sound.bank;

	lseek(bank, (off_t)sound.offsets[file], SEEK_SET);
#endif
	wav = wav64_loadfd(bank, "sfx", &(wav64_loadparms_t){ .streaming_mode = WAV64_STREAMING_FULL });
	if (wav)
		wav64_set_loop(wav, loop);
	return wav;
}

/* The voice gives its file back and takes the one it plays next. A game plays
the same few files again and again (1,700 opened in a minute on Chill Out
with 5 bots), and to open one costs reads from the cartridge, an allocation
and the codec's setup, to close one a wait for the mixer: 0.35 ms together.
So the files given back stay open, and only one that is not there is read,
for the one given back longest ago. The files' samples are not kept: each
voice streams them as ever */
static void file_exchange(int slot, int file, int loop)
{
	wav64_t *wav = sound.voices[slot].wav;
	int place = -1;

	for (int i = 0; i < KEPT_COUNT; i++)
	{
		if (!sound.kept[i].wav)
			continue;
		if (sound.kept[i].file == file && sound.kept[i].loop == loop)
		{
			place = i;
			break;
		}
		if (place < 0 || sound.kept[i].given < sound.kept[place].given)
			place = i;
	}
	if (place >= 0 && sound.kept[place].file == file && sound.kept[place].loop == loop)
		sound.voices[slot].wav = sound.kept[place].wav;
	else
	{
		if (place >= 0)
			wav64_close(sound.kept[place].wav);
		else if (wav)
			wav64_close(wav), wav = NULL;
		sound.voices[slot].wav = file_open(file, loop);
	}
	if (place >= 0)
	{
		sound.kept[place].wav = wav;
		sound.kept[place].file = sound.voices[slot].file;
		sound.kept[place].loop = sound.voices[slot].loop;
		sound.kept[place].given = ++sound.kept_clock;
	}
	sound.voices[slot].file = file;
	sound.voices[slot].loop = loop;
}

/* the voice's channel has its file; FALSE: it cannot be read */
static int voice_load(int slot, int file, int loop)
{
	unsigned long start = TICKS_READ();
	int reuse = voice_loaded(slot, file, loop);

	/* The same sound again (a gun's every shot, footsteps, impacts): its
	file still loaded in this voice or another that has stopped is taken
	as it is -- the other voice gets this one's in exchange, its old
	handles made stale -- instead of closed and loaded again from the
	cartridge (two DMAs, an allocation and the codec's setup a sound) */
	if (reuse >= 0 && reuse != slot)
	{
		wav64_t *wav = sound.voices[slot].wav;
		int old_file = sound.voices[slot].file, old_loop = sound.voices[slot].loop;

		mixer_ch_stop(FIRST_VOICE + reuse);
		sound.voices[slot].wav = sound.voices[reuse].wav;
		sound.voices[reuse].wav = wav;
		sound.voices[reuse].file = old_file;
		sound.voices[reuse].loop = old_loop;
		sound.voices[slot].file = file;
		sound.voices[slot].loop = loop;
		sound.voices[reuse].generation++;
	}
	if (reuse < 0)
		file_exchange(slot, file, loop);
	sound.close_ticks += TICKS_READ() - start;
	return sound.voices[slot].wav != NULL;
}

/* A sound that is not loaded waits, silent, until the mixer's next feed: a
shotgun's 15 pellets start 15 sounds of impact in one tick, and all but the
last four were read from the cartridge (two DMAs, an allocation and the
codec's setup) only to be replaced by the next ones, before a sample of them
was mixed. Its channel plays this meanwhile, so that it is taken for what it
is (mixer_ch_alloc: priority, loudness, age). */
static short const silence[8] __attribute__((aligned(16)));
static waveform_t waiting = {
	.name = "waiting", .bits = 16, .channels = 1, .frequency = SOUND_RATE / 2,
	.len = sizeof(silence) / sizeof(silence[0]), .mem = silence,
};

/* before each feed of the mixer: the waiting voices begin, as they would
have at once: each one's volume goes from what its channel's was */
static void voices_begin(void)
{
	for (int i = 0; i < VOICE_COUNT; i++)
	{
		int channel = FIRST_VOICE + i;

		if (!sound.voices[i].waits)
			continue;
		sound.voices[i].waits = 0;
		if (mixer_ch_playing_waveform(channel) != &waiting)
			continue; /* (stopped or taken meanwhile) */
		mixer_ch_stop(channel);
		if (!voice_load(i, sound.voices[i].next_file, sound.voices[i].next_loop))
			continue;
		unsigned long start = TICKS_READ();
		wav64_play(sound.voices[i].wav, channel);
		mixer_ch_set_priority(channel, sound.voices[i].priority);
		voice_pitch(i, sound.voices[i].pitch);
		mixer_ch_set_vol_ramp(channel, sound.voices[i].from_left, sound.voices[i].from_right, 0);
		voice_volume(i, sound.voices[i].volume, sound.voices[i].pan);
		sound.play_ticks += TICKS_READ() - start;
	}
}

long n64_voice_play(int file, float volume, float pan, float pitch, int priority, int loop)
{
	int channel, slot;

	if (!sound.offsets || file < 0 || file >= sound.file_count)
		return -1;
	if (priority < 0)
		priority = 0;
	if (priority > MIXER_PRIORITY_MAX)
		priority = MIXER_PRIORITY_MAX;
	if (mixer_ch_alloc(FIRST_VOICE, VOICE_COUNT, 1, false, priority, NULL, &channel) < 1)
	{
		sound.refused++;
		return -1;
	}
	slot = channel - FIRST_VOICE;
	unsigned long start = TICKS_READ();
	loop = loop != 0;
	if (sound.voices[slot].wav && mixer_ch_playing(channel))
		sound.stolen++;
	mixer_ch_stop(channel);
	if (voice_loaded(slot, file, loop) >= 0)
	{
		if (!voice_load(slot, file, loop))
			return -1;
		sound.voices[slot].waits = 0;
		wav64_play(sound.voices[slot].wav, channel);
	}
	else
	{
		sound.voices[slot].waits = 1;
		sound.voices[slot].from_left = sound.voices[slot].left;
		sound.voices[slot].from_right = sound.voices[slot].right;
		sound.voices[slot].next_file = file;
		sound.voices[slot].next_loop = loop;
		sound.voices[slot].priority = priority;
		mixer_ch_play(channel, &waiting);
	}
	mixer_ch_set_priority(channel, priority);
	voice_pitch(slot, pitch);
	voice_volume(slot, volume, pan);
	sound.voices[slot].volume = volume;
	sound.voices[slot].pan = pan;
	sound.voices[slot].pitch = pitch;
	sound.voices[slot].generation++;
	sound.started++;
	sound.play_ticks += TICKS_READ() - start;
	return slot | ((long)sound.voices[slot].generation << 8);
}

void n64_voice_set(long voice, float volume, float pan, float pitch)
{
	int slot = voice_slot(voice);

	if (slot < 0)
		return;
	/* (only a change worth hearing: each one starts the mixer's ramps; but
	silence always -- a fade's last step, a game's end, ends at 0) */
	if (fabsf(volume - sound.voices[slot].volume) > 0.01f || fabsf(pan - sound.voices[slot].pan) > 0.02f ||
		(volume == 0.f && sound.voices[slot].volume != 0.f))
	{
		voice_volume(slot, volume, pan);
		sound.voices[slot].volume = volume;
		sound.voices[slot].pan = pan;
	}
	if (fabsf(pitch - sound.voices[slot].pitch) > 0.003f)
	{
		voice_pitch(slot, pitch);
		sound.voices[slot].pitch = pitch;
	}
}

void n64_voice_stop(long voice)
{
	int slot = voice_slot(voice);

	if (slot >= 0)
		mixer_ch_stop(FIRST_VOICE + slot);
}

int n64_voice_playing(long voice)
{
	int slot = voice_slot(voice);

	return slot >= 0 && mixer_ch_playing(FIRST_VOICE + slot) &&
		mixer_ch_playing_waveform(FIRST_VOICE + slot) ==
			(sound.voices[slot].waits ? &waiting : &sound.voices[slot].wav->wave);
}

void n64_voice_stop_all(void)
{
	if (!sound.ready)
		return;
	for (int i = 0; i < VOICE_COUNT; i++)
		mixer_ch_stop(FIRST_VOICE + i);
}

/* The voices silent for one reason more (quiet) or one less, and heard
again when no reason is left: they go on playing (a looping sound where it
was when they are heard again; a shot's sound runs out), unheard; a volume
set meanwhile is kept for after */
static void sound_quiet(int reason, int quiet)
{
	int paused = quiet ? sound.paused | reason : sound.paused & ~reason;

	if (!sound.ready || paused == sound.paused)
		return;
	sound.paused = paused;
	for (int i = 0; i < VOICE_COUNT; i++)
	{
		if (sound.voices[i].wav || sound.voices[i].waits)
			voice_volume(i, sound.voices[i].volume, sound.voices[i].pan);
	}
}

/* the pause menu's */
void n64_sound_pause(int paused)
{
	sound_quiet(1, paused);
}

/* A round's start (port/n64/game/n64_game.c): from the round's beginning
until its first frame is shown. The mixer is fed once after each game tick
and at a frame's views and end; the held ticks can take longer than the
audio one feed gives (130-160 ms each on Infinity with every vehicle, in the
emulator (ares)), and the first frame reads every model in view between two
feeds, so the audio ran dry there, again and again, while the round's first
sounds (its vehicles, the map's ambience) played: a buzz just before the
first picture. Now those sounds play on unheard until then, and the round
is heard from its first picture.

Heard again, they fade in over HOLD_FADE_MS (sound_fade_in): they go on
from the middle of their waveforms (the map's ambience loops, an engine),
and the mixer's own volume ramp (128 samples, 6 ms) brought them in from
silence nearly at once: a small pop */
void n64_sound_hold(int held)
{
	/* (when the hold is the last reason left: the pause menu's end is not
	faded) */
	if (!held && sound.ready && sound.paused == 2)
		sound.fade = audio_get_frequency() * HOLD_FADE_MS / 1000;
	sound_quiet(2, held);
}

void n64_sound_statistics(unsigned long *started, unsigned long *stolen, unsigned long *refused)
{
	*started = sound.started;
	*stolen = sound.stolen;
	*refused = sound.refused;
	debugf("sound cpu: mixer %lu ms, files %lu ms, starting %lu ms\n", sound.poll_ticks / (TICKS_PER_SECOND / 1000),
		sound.close_ticks / (TICKS_PER_SECOND / 1000), sound.play_ticks / (TICKS_PER_SECOND / 1000));
	if (sound.level_samples)
	{
		debugf("sound level: peak %d, rms %d (of 32767)\n", sound.peak,
			(int)sqrtf((float)(sound.level_sum / sound.level_samples)));
		sound.peak = 0;
		sound.level_sum = sound.level_samples = 0;
	}
}
