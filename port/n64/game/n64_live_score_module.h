/*
N64_LIVE_SCORE_MODULE.H

LIVE SCORE (n64_live_score_stub.c): the interface of its module,
rom:/score.dso, and what its two halves tell each other -- the scores from
the game (n64_live_score_game.c), the drawing (port/n64/src/
n64_live_score.c). No other header needed.
*/

#ifndef N64_LIVE_SCORE_MODULE_H
#define N64_LIVE_SCORE_MODULE_H

#define N64_LIVE_SCORE_ENTRIES "n64_live_score_entries"

/* what a view's score shows, in the unit the game counts to its score to
win (seconds where time is set) */
struct n64_live_score
{
	/* the player's score or their team's, and the best other's */
	long mine, other;
	/* the score to win; open: none, no score ends the game */
	long limit;
	int time, open;
	/* the other's is higher: "1st" beside it, else "2nd" */
	int leads;
	/* the game's local players, and whether this view is zoomed */
	int players, zoomed;
};

struct n64_live_score_entries
{
	/* before a view's HUD, no recording open: the letters for the display
	in memory, leaving margin bytes free; 0 without */
	int (*prepare)(unsigned long margin);
	/* the view's score drawn, no recording open */
	void (*draw)(int view);
	/* the letters and the views' recordings given back */
	void (*release)(void);
	/* the heap's bytes in those recordings */
	unsigned long (*recordings)(void);
};

/* (the drawing half, for the other) whether the view has a recording; one
made of this score unless it shows it already; the recording drawn */
int n64_live_score_recorded(int view);
void n64_live_score_record(int view, const struct n64_live_score *score);
void n64_live_score_show(int view);
unsigned long n64_live_score_recordings(void);
int n64_live_score_prepare_face(unsigned long margin);
void n64_live_score_release_face(void);

#endif
