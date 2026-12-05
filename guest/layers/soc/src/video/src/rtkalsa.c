// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* "rtkalsasink": Realtek's GstRtkAlsaSink (libgstrtkalsa.so, W16P to W21P) for the emulator.
 *
 * The stock sink, a GstRtkAudioBaseSink, plays the OMX audio decoders' PCM (or framed AC-3, E-AC-3,
 * DTS, MPEG-1 passthrough) on ALSA's hw:0,4 and the audio DSP (/dev/rtkaudio), and provides the
 * pipeline clock from the DSP's reference clock (GstRtkRefClock, reached through the
 * gst.rtk.audio.info context). Here the decoders (rtkomx.c) pass the compressed stream through
 * under S16LE caps that name the stream's own (esdec.c), and this sink sends it to the host
 * (essink.c), as it does PCM and passthrough streams that come straight from a demuxer; it
 * provides a monotonic system clock as the pipeline clock, which the host follows. No ALSA, DSP,
 * reference clock or audio-info context: both ends of the link are ours, and nothing in the
 * replaced graph asks for the context. RTK_REL is the release: 16, 17, 19, 20 or 21.
 *
 * The factories, their ranks, metadata and pad templates are the stock plugin's of the chip's
 * gst_stock (stock.h). From number1 on the stock rtkalsasink is a bin around the sink, rasink: both
 * are this sink here. */
#include <gst/gst.h>
#include <string.h>
#include <syslog.h>
#include "props.h"
#include "essink.h"
#include "stock.h"

GST_DEBUG_CATEGORY_STATIC(rtkalsa_debug);
#define GST_CAT_DEFAULT rtkalsa_debug

#ifndef RTK_REL
#error "RTK_REL: 16, 17, 19, 20 or 21"
#endif

/* GstRtkAudioBaseSink's slave-method enum (libgstrtkaudio's, if it is loaded already) */
static GType slave_method_get_type(void)
{
    static gsize type;
    static const GEnumValue values[] = {
        {0, "GST_RTK_AUDIO_BASE_SINK_SLAVE_RESAMPLE", "resample"},
        {1, "GST_RTK_AUDIO_BASE_SINK_SLAVE_SKEW", "skew"},
        {2, "GST_RTK_AUDIO_BASE_SINK_SLAVE_NONE", "none"},
        {0, NULL, NULL},
    };
    if (g_once_init_enter(&type)) {
        GType t = g_type_from_name("GstRtkAudioBaseSinkSlaveMethod");
        g_once_init_leave(&type,
                          t ? t : g_enum_register_static("GstRtkAudioBaseSinkSlaveMethod", values));
    }
    return type;
}

#define R G_PARAM_READABLE
#define W G_PARAM_WRITABLE
#include "rtkalsaprops.h"
#define N_PROPS G_N_ELEMENTS(props)

typedef struct {
    EsSink parent;
    GValue values[N_PROPS];
} GstRtkAlsaSink;
typedef struct {
    EsSinkClass parent_class;
    void (*audio_underrun)(GstRtkAlsaSink *self);
} GstRtkAlsaSinkClass;
/* The abstract sink: the stock type names are its subtypes' (stock_register) */
typedef GstRtkAlsaSink GstRtkAlsaSinkBase;
typedef GstRtkAlsaSinkClass GstRtkAlsaSinkBaseClass;

static GType gst_rtk_alsa_sink_get_type(void);
G_DEFINE_ABSTRACT_TYPE(GstRtkAlsaSinkBase, gst_rtk_alsa_sink, es_sink_get_type())

static void gst_rtk_alsa_sink_set_property(GObject *obj, guint id, const GValue *value,
                                           GParamSpec *spec)
{
    GstRtkAlsaSink *self = (GstRtkAlsaSink *)obj;
    if (id < 1 || id > N_PROPS) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(value, &self->values[id - 1]);
    GST_OBJECT_UNLOCK(self);
    if (!strcmp(spec->name, "resource-info"))
        es_sink_resource_info(ES_SINK(self), value, "audio-port");
    else if (!strcmp(spec->name, "buffer-time") || !strcmp(spec->name, "latency-time"))
        syslog(LOG_INFO, "%s: %s %" G_GINT64_FORMAT " us", GST_OBJECT_NAME(self), spec->name,
               (gint64)value->data[0].v_int64); /* as g_value_get_int64 reads it (mediaport.c) */
}

static void gst_rtk_alsa_sink_get_property(GObject *obj, guint id, GValue *value, GParamSpec *spec)
{
    GstRtkAlsaSink *self = (GstRtkAlsaSink *)obj;
    if (id < 1 || id > N_PROPS) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    if (!strcmp(spec->name, "current-pts")) {
        g_value_set_uint64(value, es_sink_position(ES_SINK(self)));
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(&self->values[id - 1], value);
    GST_OBJECT_UNLOCK(self);
}

static void gst_rtk_alsa_sink_finalize(GObject *obj)
{
    props_clear(((GstRtkAlsaSink *)obj)->values, N_PROPS);
    G_OBJECT_CLASS(gst_rtk_alsa_sink_parent_class)->finalize(obj);
}

static void gst_rtk_alsa_sink_class_init(GstRtkAlsaSinkClass *klass)
{
    GObjectClass *gobject = G_OBJECT_CLASS(klass);
    gobject->set_property = gst_rtk_alsa_sink_set_property;
    gobject->get_property = gst_rtk_alsa_sink_get_property;
    gobject->finalize = gst_rtk_alsa_sink_finalize;
    props_install(gobject, props, N_PROPS);
    klass->parent_class.kind = WEBOS_MEDIA_AUDIO;
    g_signal_new("audio-underrun", G_TYPE_FROM_CLASS(klass), G_SIGNAL_RUN_LAST,
                 G_STRUCT_OFFSET(GstRtkAlsaSinkClass, audio_underrun), NULL, NULL,
                 g_cclosure_marshal_VOID__VOID, G_TYPE_NONE, 0);
}

static void gst_rtk_alsa_sink_init(GstRtkAlsaSink *self)
{
    props_init(self->values, props, N_PROPS);
    /* The pipeline clock, as the stock sink provides the DSP's */
    es_sink_provide_clock(ES_SINK(self), "rtkalsasink-clock");
}

static gboolean plugin_init(GstPlugin *plugin)
{
    GST_DEBUG_CATEGORY_INIT(rtkalsa_debug, "rtkalsasink", 0, "Realtek ALSA sink (emulator)");
    /* rtkalsasink and, from number1 on, rasink (stock.h), at their stock ranks */
    for (guint i = 0; i < G_N_ELEMENTS(stock_factories); i++)
        if (!stock_register(plugin, &stock_factories[i], gst_rtk_alsa_sink_get_type(), NULL))
            return FALSE;
    return TRUE;
}

#define PACKAGE "beanjar"
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, rtkalsa,
                  "Realtek ALSA Plugin for the emulator", plugin_init, "1.0.0", "LGPL", PACKAGE,
                  "Beanjar")
