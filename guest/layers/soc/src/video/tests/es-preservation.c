// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The owned decoder must preserve elementary bytes and timing for the host. */
#include <gst/app/gstappsrc.h>
#include <string.h>

/* The decoder's output goes to the emulator's own sink, seen by a probe on the sink's sink pad.
 * An appsink would be a consumer that needs pixels or samples: the decoder then decodes on the
 * host instead of passing the stream on (esdec.c, consumer_of). */
static GstBuffer *seen;
static GMutex lock;
static GCond cond;

static GstPadProbeReturn on_buffer(GstPad *pad, GstPadProbeInfo *info, gpointer data)
{
    g_mutex_lock(&lock);
    if (!seen)
        seen = gst_buffer_copy(GST_PAD_PROBE_INFO_BUFFER(info));
    g_cond_signal(&cond);
    g_mutex_unlock(&lock);
    return GST_PAD_PROBE_OK;
}

static void check(const char *factory, const char *sink_factory, const char *caps_text)
{
    GstElement *pipeline = gst_pipeline_new(NULL);
    GstElement *source = gst_element_factory_make("appsrc", NULL);
    GstElement *decoder = gst_element_factory_make(factory, NULL);
    GstElement *sink = gst_element_factory_make(sink_factory, NULL);
    g_assert_nonnull(decoder);
    g_assert_nonnull(sink);
    GstCaps *caps = gst_caps_from_string(caps_text);
    g_object_set(source, "caps", caps, "format", GST_FORMAT_TIME, NULL);
    gst_caps_unref(caps);
    GstPad *pad = gst_element_get_static_pad(sink, "sink");
    gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, on_buffer, NULL, NULL);
    gst_object_unref(pad);
    gst_bin_add_many(GST_BIN(pipeline), source, decoder, sink, NULL);
    g_assert_true(gst_element_link_many(source, decoder, sink, NULL));
    g_assert_cmpint(gst_element_set_state(pipeline, GST_STATE_PLAYING), !=,
                    GST_STATE_CHANGE_FAILURE);
    /* This is a transport payload, not a claim of decoding this short sample. */
    const guint8 bytes[] = {0, 0, 0, 1, 0x65, 0x88, 0x99, 0xaa};
    GstBuffer *buffer = gst_buffer_new_allocate(NULL, sizeof bytes, NULL);
    gst_buffer_fill(buffer, 0, bytes, sizeof bytes);
    GST_BUFFER_PTS(buffer) = 123 * GST_MSECOND;
    GST_BUFFER_DTS(buffer) = 100 * GST_MSECOND;
    GST_BUFFER_DURATION(buffer) = 40 * GST_MSECOND;
    g_assert_cmpint(gst_app_src_push_buffer(GST_APP_SRC(source), buffer), ==, GST_FLOW_OK);
    g_mutex_lock(&lock);
    gint64 end = g_get_monotonic_time() + 2 * G_USEC_PER_SEC;
    while (!seen && g_cond_wait_until(&cond, &lock, end))
        ;
    buffer = seen;
    seen = NULL;
    g_mutex_unlock(&lock);
    g_assert_nonnull(buffer);
    GstMapInfo map;
    g_assert_true(gst_buffer_map(buffer, &map, GST_MAP_READ));
    g_assert_cmpuint(map.size, ==, sizeof bytes);
    g_assert_cmpint(memcmp(map.data, bytes, sizeof bytes), ==, 0);
    g_assert_cmpuint(GST_BUFFER_PTS(buffer), ==, 123 * GST_MSECOND);
    g_assert_cmpuint(GST_BUFFER_DTS(buffer), ==, 100 * GST_MSECOND);
    g_assert_cmpuint(GST_BUFFER_DURATION(buffer), ==, 40 * GST_MSECOND);
    gst_buffer_unmap(buffer, &map);
    gst_buffer_unref(buffer);
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(pipeline);
}

int main(int argc, char **argv)
{
    gst_init(&argc, &argv);
    check("lxvideodec", "lxvideosink",
          "video/x-h264,stream-format=byte-stream,alignment=au,width=640,height=360");
    check("aac_audiodec", "audiosink",
          "audio/mpeg,mpegversion=4,stream-format=adts,rate=48000,channels=2");
    /* MP3 goes to aac_audiodec as on the set (its template is all of audio/mpeg) */
    check("aac_audiodec", "audiosink",
          "audio/mpeg,mpegversion=1,layer=3,rate=44100,channels=2,parsed=true");
    return 0;
}
