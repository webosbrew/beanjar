// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* beanjar-vnc's remote socket (host/vnc/remote.c): `beanjar remote pipe`'s lines, as
 * display/pipe.py's remote_pipe answers them: the buttons, the pointer and touches in a frame or in
 * display pixels, the errors, the rotation lines, and what is released at the end. The lines the
 * viewer's core writes (remote-proto.c) are among them. */
#include "../../../host/viewer/core/remote-proto.h"
#include "../../../host/vnc/remote.h"

#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c);                                    \
            failures++;                                                                            \
        }                                                                                          \
    } while (0)

struct log {
    char text[1024];
    unsigned w, h; /* 0: no picture yet */
};
static void note(struct log *l, const char *fmt, unsigned a, unsigned b, unsigned c, unsigned d)
{
    size_t used = strlen(l->text);
    snprintf(l->text + used, sizeof l->text - used, fmt, a, b, c, d);
}
static int op_ir(void *u, unsigned code, int down)
{
    note(u, "ir %u %u;", code, (unsigned)down, 0, 0);
    return 0;
}
static int op_display(void *u, unsigned *w, unsigned *h)
{
    struct log *l = u;
    *w = l->w;
    *h = l->h;
    return l->w != 0;
}
static void op_pointer(void *u, unsigned x, unsigned y, unsigned b)
{
    note(u, "ptr %u %u %u;", x, y, b, 0);
}
static void op_touch(void *u, unsigned k, unsigned s, unsigned x, unsigned y)
{
    note(u, "touch %u %u %u %u;", k, s, x, y);
}

static void setup(struct remote_session *s, struct remote_ops *ops, struct log *l, int touch)
{
    memset(l, 0, sizeof *l);
    l->w = 1920;
    l->h = 1080;
    *ops = (struct remote_ops){op_ir, op_display, op_pointer, op_touch, l, touch};
    remote_session_init(s, ops);
}

/* the answer to one line, "" for none */
static const char *ask(struct remote_session *s, const char *line)
{
    static char out[REMOTE_LINE_MAX];
    out[0] = 0;
    remote_session_line(s, line, out, sizeof out);
    return out;
}

int main(void)
{
    struct remote_session s;
    struct remote_ops ops;
    struct log l;
    char line[128];

    /* buttons: numbers as Python reads them, a held one released at the end */
    setup(&s, &ops, &l, 0);
    CHECK(!strcmp(ask(&s, "down 0x7c"), ""));
    CHECK(!strcmp(ask(&s, "up 124"), ""));
    CHECK(!strcmp(ask(&s, "  down   0xdb30 \r"), ""));
    CHECK(!strcmp(l.text, "ir 124 1;ir 124 0;ir 56112 1;"));
    remote_session_release(&s);
    CHECK(!strcmp(l.text, "ir 124 1;ir 124 0;ir 56112 1;ir 56112 0;"));
    remote_session_release(&s); /* nothing held now: nothing more */
    CHECK(strstr(l.text, "ir 56112 0;") &&
          !strstr(strstr(l.text, "ir 56112 0;") + 1, "ir 56112 0;"));
    CHECK(remote_line_ir(line, sizeof line, 0xdb30, 1) > 0);
    CHECK(!strcmp(ask(&s, line), ""));
    CHECK(!strcmp(ask(&s, ""), ""));
    CHECK(!strcmp(ask(&s, "  \n"), ""));
    CHECK(
        !strcmp(ask(&s, "up 0x300"), "error: IR code 0x300 is not 0 to 255 or 0xdb00 to 0xdbff\n"));
    CHECK(!strncmp(ask(&s, "down HOME"), "error: no key HOME", 18));
    CHECK(!strcmp(ask(&s, "down"), "error: not 'down CODE' or 'up CODE': down\n"));
    CHECK(!strcmp(ask(&s, "press 1"), "error: not 'down CODE' or 'up CODE': press 1\n"));
    CHECK(!strncmp(ask(&s, "down 010"), "error: no key 010", 17));

    /* the pointer: a 1920x1080 display in a 1280x800 frame is 1280x720 at y 40 */
    setup(&s, &ops, &l, 0);
    CHECK(!strcmp(ask(&s, "pointer 640 400 1 1280x800"), ""));
    CHECK(!strcmp(l.text, "ptr 960 540 1;"));
    CHECK(!strcmp(ask(&s, "pointer 0 0 1 1280x800"), "")); /* clamped into the picture's corner */
    CHECK(strstr(l.text, "ptr 0 0 1;"));
    CHECK(!strcmp(ask(&s, "pointer 5000 5000 0 1280x800"), ""));
    CHECK(strstr(l.text, "ptr 1919 1079 0;"));
    CHECK(remote_line_pointer(line, sizeof line, 640, 400, 1, 1280, 800) > 0);
    CHECK(!strcmp(ask(&s, line), ""));
    CHECK(!strcmp(ask(&s, "pointer 1 2 8 1280x800"),
                  "error: not 'pointer X Y BUTTONS WxH': pointer 1 2 8 1280x800\n"));
    CHECK(!strncmp(ask(&s, "pointer 1 2 0 0x800"), "error: not 'pointer", 19));
    CHECK(!strncmp(ask(&s, "pointer 1 2 0"), "error: not 'pointer", 19));
    CHECK(!strncmp(ask(&s, "pointer -1 2 0 10x10"), "error: not 'pointer", 19));
    l.text[0] = 0;
    CHECK(!strcmp(ask(&s, "pointer 640 400 1 1280x800"), ""));
    remote_session_release(&s); /* the button held goes up where the pointer is */
    CHECK(!strcmp(l.text, "ptr 960 540 1;ptr 960 540 0;"));
    l.w = 0;
    CHECK(!strcmp(ask(&s, "pointer 1 1 0 10x10"),
                  "error: no picture yet (the guest has not drawn)\n"));

    /* touches: no touch screen, then one */
    setup(&s, &ops, &l, 0);
    CHECK(!strcmp(ask(&s, "touch begin 0 10 10"), "error: this model has no touch screen\n"));
    CHECK(!strcmp(ask(&s, "touch begin 0 10"),
                  "error: not 'touch KIND SLOT X Y [WxH]': touch begin 0 10\n"));
    setup(&s, &ops, &l, 1);
    CHECK(!strcmp(ask(&s, "touch begin 0 100 200"), ""));
    CHECK(!strcmp(ask(&s, "touch begin 1 1900 1000"), ""));
    CHECK(!strcmp(ask(&s, "touch move 0 101 201"), ""));
    CHECK(!strcmp(ask(&s, "touch end 0 101 201"), ""));
    CHECK(!strcmp(l.text,
                  "touch 0 0 100 200;touch 0 1 1900 1000;touch 1 0 101 201;touch 2 0 101 201;"));
    remote_session_release(&s); /* slot 1 is still down: ended where it was */
    CHECK(strstr(l.text, ";touch 2 1 1900 1000;") &&
          !strstr(l.text, "touch 2 0 101 201;touch 2 0"));
    CHECK(!strncmp(ask(&s, "touch hover 0 1 1"),
                   "error: no touch kind hover: begin, move, end or cancel", 53));
    CHECK(!strcmp(ask(&s, "touch begin 10 1 1"), "error: touch slot 10 is not 0 to 9\n"));
    CHECK(!strcmp(ask(&s, "touch begin 0 2000 5"),
                  "error: a position inside the 1920x1080 display\n"));
    /* in a frame: a begin outside the picture is refused, a move or end clamped */
    l.text[0] = 0;
    CHECK(!strcmp(ask(&s, "touch begin 0 640 10 1280x800"),
                  "error: 640,10 is outside the TV picture of the 1280x800 frame (1280x720 at "
                  "0,40)\n"));
    CHECK(!strcmp(ask(&s, "touch begin 0 640 400 1280x800"), ""));
    CHECK(!strcmp(ask(&s, "touch move 0 9999 9999 1280x800"), ""));
    CHECK(!strcmp(l.text, "touch 0 0 960 540;touch 1 0 1919 1079;"));
    CHECK(remote_line_touch(line, sizeof line, 2, 0, 640, 400, 1280, 800) > 0);
    CHECK(!strcmp(ask(&s, line), ""));
    CHECK(strstr(l.text, "touch 2 0 960 540;"));

    /* rotation: said at the first look and at each change; no report is 0 */
    char out[REMOTE_LINE_MAX];
    setup(&s, &ops, &l, 0);
    CHECK(remote_session_rotation(&s, -1, out, sizeof out) > 0 && !strcmp(out, "rotation 0\n"));
    CHECK(remote_session_rotation(&s, 0, out, sizeof out) == 0);
    CHECK(remote_session_rotation(&s, 270, out, sizeof out) > 0 && !strcmp(out, "rotation 270\n"));
    CHECK(remote_session_rotation(&s, 270, out, sizeof out) == 0);
    int d;
    CHECK(remote_said("rotation 270", &d) == 1 && d == 270);
    CHECK(remote_said("error: no", &d) == 3);
    const char *file = "rotation=90\nnoise\nrotation=270\n";
    CHECK(remote_rotation_parse(file, strlen(file)) == 270);
    file = "rotation=90\nrotation=45\nrotation=\n";
    CHECK(remote_rotation_parse(file, strlen(file)) == 90);
    file = "";
    CHECK(remote_rotation_parse(file, 0) == -1);
    file = "  rotation=180  ";
    CHECK(remote_rotation_parse(file, strlen(file)) == 180);

    /* the letterboxed box, as framing.py's picture_box */
    int x, y, w, h;
    remote_picture_box(1280, 800, 1920, 1080, &x, &y, &w, &h);
    CHECK(x == 0 && y == 40 && w == 1280 && h == 720);
    remote_picture_box(1000, 1000, 1920, 1080, &x, &y, &w, &h);
    CHECK(x == 0 && y == 219 && w == 1000 && h == 562);
    remote_picture_box(2000, 800, 1920, 1080, &x, &y, &w, &h);
    CHECK(x == 289 && y == 0 && w == 1422 && h == 800);

    if (failures)
        return 1;
    puts("ok");
    return 0;
}
