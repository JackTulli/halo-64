/*
ERRORS.H
*/

#ifndef __ERRORS_H
#define __ERRORS_H
#pragma once

/* ---------- constants */

enum
{
	_error_immediate = 0,
	_error_delayed,
	_error_silent,
	_error_log,
	NUMBER_OF_ERROR_MESSAGE_PRIORITIES,
};

enum
{
	ERROR_MESSAGE_BUFFER_MAXIMUM_SIZE = 2048,
};

/* ---------- structures */

struct error_global_data
{
	boolean delayed;
	boolean output_to_debug_file;
	boolean display_state;
	boolean recursion_lock;
	boolean overflow_suppression;
	boolean suppress_all;
	short message_buffer_size;
#ifndef HALO_N64 /* the text of halt_and_catch_fire's page, not drawn there */
	char message_buffer[ERROR_MESSAGE_BUFFER_MAXIMUM_SIZE];
#endif
};

/* ---------- prototypes/ERRORS.C */

void errors_initialize(
	void);
void errors_dispose(
	void);
void errors_output_to_debug_file(
	boolean output_to_debug_file);
void errors_overflow_suppression_enable(
	boolean overflow_suppression);
char *error_get(
	void);
boolean errors_handle(
	void);
void errors_clear(
	void);
#ifdef HALO_N64
/* (cold: the game calls it from inside hot functions, on paths it should
never take; GCC lays those out of the way of the rest) */
__attribute__((cold))
#endif
void error(
	short priority,
	const char *format,
	...);

void write_to_error_file(
	char *string,
	boolean date);

/* ---------- globals */

extern struct error_global_data error_globals;

/* ---------- public code */



#endif // __ERRORS_H
