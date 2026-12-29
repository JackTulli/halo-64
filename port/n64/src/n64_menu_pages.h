/*
N64_MENU_PAGES.H

The main menu's CONTROLS and CONTROL STYLE pages are a module
(rom:/menupages.dso, n64_menu_pages.c), loaded while one of them shows and
given back when the menu leaves them: a game keeps none of their code. Here
what the menu (n64_menu.c) and the module share: the screen's layout, the
colours, and the menu's drawing (n64_menu.c), which the module imports.
*/

#ifndef N64_MENU_PAGES_H
#define N64_MENU_PAGES_H

/* The menu's screens are laid out on its 640x480 interlaced screen
(n64_render_set_menu_display), the size Halo's fonts and pictures were made
for: text at its own size. What matters stays inside what every television
shows, ~5% in from the edges; lines are two pixels thick (a one-pixel line
is in one field of the two and flickers on an interlaced television) */
#define SCREEN_W 640
#define SCREEN_H 480
#define SAFE_LEFT 32
#define SAFE_RIGHT (SCREEN_W - 32)
#define SAFE_BOTTOM (SCREEN_H - 24)
#define LINE 2
#define FRAME_COLOR 0xFF8CC0FFu
#define CHOSEN_COLOR 0xA0306CB8u
#define TEXT_COLOR 0xFF8CC0FFu
#define TEXT_BRIGHT 0xFFFFFFFFu
#define TEXT_DIM 0xC05880B0u
#define TEXT_WARNING 0xFFFFA040u
/* the page's foot line */
#define HINT_Y 454
/* the controller's buttons in a line of text: in a row, and in a note, a
hint or a help line */
#define ROW_BUTTON(font) (n64_font_cap_height(font) + 2)
#define HINT_BUTTON(font) (n64_font_cap_height(font) + 4)

/* the menu's drawing (n64_menu.c), under these names in both */
#define squeeze() n64_menu_squeeze()
#define squeezed_x(x) n64_menu_squeezed_x(x)
#define menu_text(...) n64_menu_text(__VA_ARGS__)
#define panel(...) n64_menu_panel(__VA_ARGS__)
#define frame_line(...) n64_menu_frame_line(__VA_ARGS__)
#define chosen(...) n64_menu_chosen(__VA_ARGS__)
#define text_centered(...) n64_menu_text_centered(__VA_ARGS__)
#define text_fit(...) n64_menu_text_fit(__VA_ARGS__)
#define text_centered_fit(...) n64_menu_text_centered_fit(__VA_ARGS__)
#define pulsing() n64_menu_pulsing()
#define page(...) n64_menu_page(__VA_ARGS__)
#define box(...) n64_menu_box(__VA_ARGS__)
#define foot_band() n64_menu_foot_band()
#define hints(...) n64_menu_hints(__VA_ARGS__)
#define line(...) n64_menu_line(__VA_ARGS__)
#define line_fit(...) n64_menu_line_fit(__VA_ARGS__)
#define controls_owners(...) n64_menu_controls_owners(__VA_ARGS__)

struct n64_font;
float n64_menu_squeeze(void);
float n64_menu_squeezed_x(float x);
void n64_menu_text(struct n64_font *font, int x, int y, unsigned long color, const char *text);
void n64_menu_panel(int x0, int y0, int x1, int y1, unsigned long argb);
void n64_menu_frame_line(int x0, int y0, int x1, int y1, unsigned long argb);
void n64_menu_chosen(int x0, int y0, int x1, int y1);
void n64_menu_text_centered(struct n64_font *font, int center, int y, unsigned long color, const char *text);
void n64_menu_text_fit(struct n64_font *font, int x, int y, unsigned long color, const char *text, int width);
void n64_menu_text_centered_fit(struct n64_font *font, int center, int y, unsigned long color, const char *text,
	int width);
unsigned long n64_menu_pulsing(void);
void n64_menu_page(const char *title, const char *note);
void n64_menu_box(int x0, int y0, int x1, int y1);
void n64_menu_foot_band(void);
void n64_menu_hints(const char *text);
float n64_menu_line(struct n64_font *font, float x, int y, unsigned long color, const char *text, float scale, int h,
	int draw);
void n64_menu_line_fit(struct n64_font *font, float x, int y, int align, unsigned long color, const char *text,
	float maximum, int h);
void n64_menu_controls_owners(signed char pairs[4], int owner[4]);

/* the module's file and its one export: the two pages, drawn with the
menu's fonts; CONTROLS with the controller whose help shows (control_pad)
and each controller's chosen row, CONTROL STYLE for layout_pad */
#define N64_MENU_PAGES_MODULE "rom:/menupages.dso"
#define N64_MENU_PAGES_ENTRIES "n64_menu_pages_entries"
struct n64_menu_pages_entries
{
	void (*controls)(struct n64_font *small, struct n64_font *large, int control_pad, const int *control_row);
	void (*layout)(struct n64_font *small, struct n64_font *large, int layout_pad);
};

#endif
