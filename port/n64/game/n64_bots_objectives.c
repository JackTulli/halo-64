/*
N64_BOTS_OBJECTIVES.C

The bots' module for a game with objectives and for SCREEN CHEAT, whose
bots have a role too, rom:/bots_objectives.dso: n64_bots.c with its
objectives section. Plain Slayer's, rom:/bots.dso, is n64_bots.c without
it, so none of it is in memory there (n64_bots_stub.c loads one of them).
*/

#define BOT_OBJECTIVES 1
#include "n64_bots.c"
