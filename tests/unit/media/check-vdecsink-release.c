// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* vdecsink's request pads (guest/layers/soc/src/video/src/vdecsink.c) against this machine's
 * GStreamer: each pad's internal sink outlives the bin's dispose. GstBin's dispose removes the
 * children before GstElement's releases the request pads, so a bin dropped with its pads still
 * requested (WebKit's MSE pipeline on webOS 1) calls release_pad after the sink left the bin; a
 * sink the pad did not hold was freed by then. Built with AddressSanitizer, which reports such a
 * use. Prints TAP; exit status 0 only if every check passed. */
#include "../../../guest/layers/soc/src/video/src/vdecsink.c"

#include <stdarg.h>

static int n, failed;
static void ok(int cond, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("%s %d - ", cond ? "ok" : "not ok", ++n);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    failed += !cond;
}

static void gone(gpointer data, GObject *obj)
{
    (void)obj;
    *(gboolean *)data = TRUE;
}

/* A bin with one requested pad, whose internal sink sets *freed when it is finalized. */
static GstElement *bin_with_pad(GstPad **pad, gboolean *freed)
{
    GstElement *bin = gst_element_factory_make("vdecsink", NULL);
    GstPadTemplate *templ =
        gst_element_class_get_pad_template(GST_ELEMENT_GET_CLASS(bin), "sink_%d");
    *pad = gst_element_request_pad(bin, templ, NULL, NULL);
    GObject *sink = g_object_get_data(G_OBJECT(*pad), "vdecsink-output");
    *freed = FALSE;
    if (sink)
        g_object_weak_ref(sink, gone, freed);
    return bin;
}

int main(int argc, char **argv)
{
    GstPad *pad;
    gboolean freed;
    gst_init(&argc, &argv);
    g_log_set_always_fatal(G_LOG_LEVEL_CRITICAL | G_LOG_LEVEL_WARNING);
    plugin_init(NULL);

    /* released, then the bin dropped: the sink leaves the bin at the release */
    GstElement *bin = bin_with_pad(&pad, &freed);
    ok(pad != NULL && GST_BIN_NUMCHILDREN(bin) == 1, "a requested pad adds its sink to the bin");
    gst_element_release_request_pad(bin, pad);
    ok(GST_BIN_NUMCHILDREN(bin) == 0, "releasing the pad removes its sink from the bin");
    ok(freed, "and frees it");
    gst_object_unref(pad);
    gst_object_unref(bin);

    /* dropped with the pad still requested: the bin's dispose removes the sink first */
    bin = bin_with_pad(&pad, &freed);
    gst_element_set_state(bin, GST_STATE_READY);
    gst_element_set_state(bin, GST_STATE_NULL);
    gst_object_unref(bin);
    ok(freed, "a bin dropped with its pad requested frees the sink after releasing the pad");
    gst_object_unref(pad);

    printf("1..%d\n", n);
    return failed != 0;
}
