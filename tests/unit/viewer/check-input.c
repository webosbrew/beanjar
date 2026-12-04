// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The viewer core's calls to QEMU's console (host/viewer/core/input.c) against a stand-in on a
 * peer-to-peer connection that answers only when told, as a stalled QEMU would: pointer motion
 * keeps one SetAbsPosition unanswered at a time and sends the latest position when it is answered;
 * a button sends the position that waits before itself; keys are not held back. */
#define _POSIX_C_SOURCE 200809L
#include "../../../host/viewer/core/input.h"
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>

static int failures;
static GPtrArray *held; /* the invocations not answered yet */
static GString *seen;   /* the calls in the order they came: "abs X Y;", "press N;", "key N;" */

static void method(GDBusConnection *c, const gchar *sender, const gchar *path, const gchar *iface,
                   const gchar *name, GVariant *args, GDBusMethodInvocation *inv, gpointer data)
{
    (void)c, (void)sender, (void)path, (void)data;
    unsigned a = 0, b = 0;
    if (!strcmp(name, "SetAbsPosition")) {
        g_variant_get(args, "(uu)", &a, &b);
        g_string_append_printf(seen, "abs %u %u;", a, b);
    } else {
        g_variant_get(args, "(u)", &a);
        g_string_append_printf(seen, "%s%s %u;", strstr(iface, "Keyboard") ? "key-" : "",
                               !strcmp(name, "Press") ? "press" : "release", a);
    }
    g_ptr_array_add(held, inv);
}

static const char XML[] =
    "<node>"
    "<interface name='org.qemu.Display1.Mouse'>"
    "<method name='SetAbsPosition'><arg type='u' direction='in'/><arg type='u' direction='in'/>"
    "</method><method name='Press'><arg type='u' direction='in'/></method>"
    "<method name='Release'><arg type='u' direction='in'/></method></interface>"
    "<interface name='org.qemu.Display1.Keyboard'>"
    "<method name='Press'><arg type='u' direction='in'/></method>"
    "<method name='Release'><arg type='u' direction='in'/></method></interface>"
    "</node>";

static void spin(int ms)
{
    gint64 end = g_get_monotonic_time() + ms * 1000;
    while (g_get_monotonic_time() < end)
        g_main_context_iteration(NULL, FALSE);
}

/* answers every held call, oldest first */
static void answer(void)
{
    GPtrArray *now = held;
    held = g_ptr_array_new();
    for (unsigned i = 0; i < now->len; i++)
        g_dbus_method_invocation_return_value(now->pdata[i], NULL);
    g_ptr_array_free(now, TRUE);
    spin(50);
}

static void expect(const char *what, const char *want)
{
    if (strcmp(seen->str, want)) {
        printf("FAIL %s: got \"%s\", want \"%s\"\n", what, seen->str, want);
        failures++;
    } else {
        printf("ok %s\n", what);
    }
    g_string_truncate(seen, 0);
}

struct opened {
    GDBusConnection *c;
};
static void opened(GObject *src, GAsyncResult *res, gpointer data)
{
    (void)src;
    GError *e = NULL;
    ((struct opened *)data)->c = g_dbus_connection_new_finish(res, &e);
    if (e) {
        printf("FAIL server connection: %s\n", e->message);
        g_error_free(e);
    }
}

int main(void)
{
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv)) {
        perror("socketpair");
        return 1;
    }
    held = g_ptr_array_new();
    seen = g_string_new(NULL);
    gchar *guid = g_dbus_generate_guid();
    GSocket *ss = g_socket_new_from_fd(sv[0], NULL), *cs = g_socket_new_from_fd(sv[1], NULL);
    GSocketConnection *sconn = g_socket_connection_factory_create_connection(ss);
    GSocketConnection *cconn = g_socket_connection_factory_create_connection(cs);
    struct opened server = {0};
    g_dbus_connection_new(G_IO_STREAM(sconn), guid,
                          G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_SERVER |
                              G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_ALLOW_ANONYMOUS,
                          NULL, NULL, opened, &server);
    GError *e = NULL;
    GDBusConnection *client = NULL;
    /* the client's handshake blocks until the server answers it: the server's runs in this
     * thread's context, so the client opens asynchronously too */
    struct opened cl = {0};
    g_dbus_connection_new(G_IO_STREAM(cconn), NULL, G_DBUS_CONNECTION_FLAGS_AUTHENTICATION_CLIENT,
                          NULL, NULL, opened, &cl);
    gint64 end = g_get_monotonic_time() + 5 * G_USEC_PER_SEC;
    while ((!server.c || !cl.c) && g_get_monotonic_time() < end)
        g_main_context_iteration(NULL, TRUE);
    client = cl.c;
    if (!server.c || !client) {
        printf("FAIL no peer connection\n");
        return 1;
    }
    GDBusNodeInfo *node = g_dbus_node_info_new_for_xml(XML, &e);
    static const GDBusInterfaceVTable vt = {method, NULL, NULL, {0}};
    for (int i = 0; node->interfaces[i]; i++)
        g_dbus_connection_register_object(server.c, "/org/qemu/Display1/Console_0",
                                          node->interfaces[i], &vt, NULL, NULL, &e);

    struct input in = {0};
    in.bus = client;
    in.width = 1920;
    in.height = 1080;

    /* QEMU does not answer: 100 positions are one call, the first */
    for (unsigned i = 0; i < 100; i++)
        input_abs(&in, i, i);
    spin(100);
    expect("100 positions while the first is unanswered: one call", "abs 0 0;");
    if (in.coalesced != 98) {
        printf("FAIL coalesced=%u, want 98 (the 2nd to the 99th replaced)\n", in.coalesced);
        failures++;
    }
    /* it answers: the latest position goes, and only it */
    answer();
    expect("the answer sends the latest position", "abs 99 99;");
    answer();
    expect("nothing more waits", "");

    /* a button while a position waits: the position first, then the button */
    input_abs(&in, 5, 5);
    input_abs(&in, 6, 6);
    input_abs(&in, 7, 7);
    input_button_edge(&in, 0, 1);
    spin(100);
    expect("a press sends the waiting position before itself", "abs 5 5;abs 7 7;press 0;");
    answer();
    expect("and nothing after it is answered", "");

    /* keys are not held back by unanswered calls */
    input_abs(&in, 8, 8);
    input_key(&in, 0x1e, 1);
    input_key(&in, 0x1e, 0);
    spin(100);
    expect("keys go while a position is unanswered", "abs 8 8;key-press 30;key-release 30;");
    answer();
    answer();

    /* a turned guest (portrait): the tablet position that puts LG's pointer at the display pixel,
     * the inverse of what libim does to it (measured on a 1920x1080 N21D: tablet 400,200 lands at
     * 355,680 for rotation 270 (turn 1), 1520,880 for 180 (2), 1565,400 for 90 (3)) */
    static const struct {
        int turn;
        unsigned x, y;
        const char *want;
    } turned[] = {
        {1, 355, 680, "abs 399 199;"},
        {2, 1520, 880, "abs 399 199;"},
        {3, 1565, 400, "abs 400 199;"},
        {0, 355, 680, "abs 355 680;"},
    };
    for (unsigned i = 0; i < sizeof turned / sizeof *turned; i++) {
        in.turn = turned[i].turn;
        input_abs(&in, turned[i].x, turned[i].y);
        spin(100);
        char what[64];
        snprintf(what, sizeof what, "a position of a guest turned %d quarters", turned[i].turn);
        expect(what, turned[i].want);
        answer();
    }
    if (in.pending) {
        printf("FAIL %u calls still pending\n", in.pending);
        failures++;
    }
    if (in.errors) {
        printf("FAIL %u call errors\n", in.errors);
        failures++;
    }
    printf("%s\n", failures ? "FAIL" : "PASS");
    return failures ? 1 : 0;
}
