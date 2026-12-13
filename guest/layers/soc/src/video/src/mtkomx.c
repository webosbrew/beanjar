// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* libgstomx.so: MediaTek's gst-omx plugin (W15L) for the emulator.
 *
 * The stock plugin (gst-omx 1.2.0, "gst-plugins-mtka5lr") wraps the OpenMAX IL components of
 * libmtal.so, MediaTek's whole user-side MTAL, which also exports the IL core: one factory per
 * section of /etc/xdg/gstomx.conf, named after the section (omxmtkh264dec, omxmtkaacdec, ...), of
 * the class its type-name names, at its rank. Unlike MStar's and Realtek's, the sinks are in it
 * too: omxmtkvideosink (component VomxSink, over /dev/vomx and the b2r display path) and
 * omxmtkaudiosink (AomxSink, /dev/aomx), which gstcool.conf makes the default sinks. The video
 * decoders give the sink frames in MediaTek's frame buffer memory, the audio decoders PCM.
 *
 * libmtal.so itself stays stock: tvservice and LG's HAL run on it (over mtk.ko). Only gst-omx
 * loads it as an IL core, so the stand-in is this plugin, as on MStar's and Realtek's chips: the
 * factories are registered the same way, from the same file (omxconf.c), with the stock classes'
 * metadata, pad templates and properties (mtkomxclasses.h; gst-inspect-1.0 in the live guest),
 * and nothing is decoded: the decoders pass the compressed stream through under raw caps of their
 * src template that name the stream's own (esdec.c), and the two sinks send it to the host
 * (essink.c) on the channel of resource-info's video-port or audio-port. The audio decoders'
 * buffers go length-prefixed (es_dec_length_prefix), as Realtek's, so nothing between them and the
 * sink can cut an AAC frame down to whole PCM frames. The stock sinks provide no clock (the
 * pipeline's is the system clock); these do not either. */
#include <gst/gst.h>
#include <string.h>
#include <syslog.h>
#define PROPS_UCHAR /* "svp-version" */
#include "props.h"
#include "esdec.h"
#include "essink.h"
#include "streaminfo.h"
#include "omxconf.h"

GST_DEBUG_CATEGORY_STATIC(omx_debug);
#define GST_CAT_DEFAULT omx_debug

enum omx_kind { OMX_VIDEO_DEC, OMX_AUDIO_DEC };
struct omx_class {
    const char *type_name;
    enum omx_kind kind;
    const char *long_name, *description, *author;
    const char *sink_caps, *src_caps;
};
static const struct omx_class omx_classes[] = {
#include "mtkomxclasses.h"
};

#define R G_PARAM_READABLE
#define W G_PARAM_WRITABLE

/* ---- the decoders ---- */

/* As gst-inspect-1.0 lists GstOMXMTKVideoDec's and GstOMXMTKAudioDec's (after GstVideoDecoder's
 * none and GstAudioDecoder's three) */
static const struct prop_def vprops[] = {
    {"resource-info", "resource information", PROP_STRUCTURE, 0},
    {"decoded-size", "Total received buffer size before next seek", G_TYPE_UINT64, 0, NULL, R},
    {"undecoded-size", "Total undecoded size before next seek", G_TYPE_UINT64, 0, NULL, R},
    {"svp-version", "SVP version number", G_TYPE_UCHAR, 0},
    {"app-type", "cache app tpye set by app", G_TYPE_STRING, 0},
};
static const struct prop_def aprops[] = {
    {"min-latency", "Aggregate output data to a minimum of latency time (ns)", G_TYPE_INT64, 0},
    {"tolerance", "Perfect ts while timestamp jitter/imperfection within tolerance (ns)",
     G_TYPE_INT64, 0},
    {"plc", "Perform packet loss concealment (if supported)", G_TYPE_BOOLEAN, 0},
    {"resource-info", "resource information", PROP_STRUCTURE, 0},
    {"decoded-size", "Total received buffer size before next seek", G_TYPE_UINT64, 0, NULL, R},
    {"undecoded-size", "Total undecoded size before next seek", G_TYPE_UINT64, 0, NULL, R},
    {"app-type", "cache app type set by app", G_TYPE_STRING, 0},
};
#define N_VPROPS G_N_ELEMENTS(vprops)
#define N_APROPS G_N_ELEMENTS(aprops)
#define N_DPROPS (N_VPROPS > N_APROPS ? N_VPROPS : N_APROPS)

typedef struct {
    GstElement parent;
    struct es_dec dec; /* first after the parent: esdec.c */
    GValue values[N_DPROPS];
} GstOMXDec;
typedef struct {
    GstElementClass parent_class;
    const struct omx_class *omx;
    const struct prop_def *props;
    guint n_props;
    void (*svp_handle)(GstOMXDec *self, gulong arg);
} GstOMXDecClass;
#define OMX_DEC_CLASS(obj) ((GstOMXDecClass *)G_OBJECT_GET_CLASS(obj))

static GstElementClass *dec_parent_class;

/* The decoder's src caps: want, fixed within its src template */
static GstCaps *fixed_src_caps(GstElement *element, GstCaps *want)
{
    GstCaps *templ = gst_pad_get_pad_template_caps(((GstOMXDec *)element)->dec.srcpad);
    GstCaps *caps = gst_caps_intersect(want, templ);
    if (gst_caps_is_empty(caps)) {
        gst_caps_unref(caps);
        caps = gst_caps_copy(templ);
    }
    gst_caps_unref(templ);
    gst_caps_unref(want);
    caps = gst_caps_truncate(caps);
    return gst_caps_fixate(caps);
}

/* The video envelope: raw video of the stream's size and rate (the template has no format; LG's
 * decproxy wants one, so NV12, the YUV 4:2:0 of MediaTek's decoders) */
static GstCaps *video_raw_caps(GstElement *element, GstCaps *es)
{
    struct stream_info info;
    stream_info_from_caps(&info, es);
    return fixed_src_caps(
        element,
        gst_caps_new_simple(
            "video/x-raw", "format", G_TYPE_STRING, "NV12", "interlace-mode", G_TYPE_STRING,
            "progressive", "width", G_TYPE_INT, info.width >= 16 ? (gint)info.width : 1920,
            "height", G_TYPE_INT, info.height >= 16 ? (gint)info.height : 1080, "framerate",
            GST_TYPE_FRACTION, info.fps_n > 0 ? info.fps_n : 0, info.fps_n > 0 ? info.fps_d : 1,
            "pixel-aspect-ratio", GST_TYPE_FRACTION, (gint)(info.par_n ? info.par_n : 1),
            (gint)(info.par_d ? info.par_d : 1), NULL));
}

/* The audio envelope: what the decoders give, S16LE stereo at 48 kHz (their template's rate) */
static GstCaps *audio_raw_caps(GstElement *element, GstCaps *es)
{
    return fixed_src_caps(element,
                          gst_caps_new_simple("audio/x-raw", "format", G_TYPE_STRING, "S16LE",
                                              "layout", G_TYPE_STRING, "interleaved", "rate",
                                              G_TYPE_INT, 48000, "channels", G_TYPE_INT, 2, NULL));
}

static void omx_dec_set_property(GObject *obj, guint id, const GValue *value, GParamSpec *spec)
{
    GstOMXDec *self = (GstOMXDec *)obj;
    GstOMXDecClass *klass = OMX_DEC_CLASS(obj);
    if (id < 1 || id > klass->n_props) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(value, &self->values[id - 1]);
    GST_OBJECT_UNLOCK(self);
    if (G_VALUE_HOLDS(value, GST_TYPE_STRUCTURE)) {
        const GstStructure *s = gst_value_get_structure(value);
        gchar *str = s ? gst_structure_to_string(s) : NULL;
        syslog(LOG_INFO, "%s: %s %s", GST_OBJECT_NAME(self), spec->name, str ? str : "(null)");
        g_free(str);
    }
}

static void omx_dec_get_property(GObject *obj, guint id, GValue *value, GParamSpec *spec)
{
    GstOMXDec *self = (GstOMXDec *)obj;
    GstOMXDecClass *klass = OMX_DEC_CLASS(obj);
    if (id < 1 || id > klass->n_props) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    if (!strcmp(spec->name, "decoded-size") || !strcmp(spec->name, "undecoded-size")) {
        g_value_set_uint64(value, 0); /* nothing waits in a decoder */
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(&self->values[id - 1], value);
    GST_OBJECT_UNLOCK(self);
}

static void svp_handle(GstOMXDec *self, gulong arg)
{
    GST_INFO_OBJECT(self, "svp-handle %lu: no secure video path", arg);
}

static void omx_dec_finalize(GObject *obj)
{
    es_dec_clear((struct es_dec_element *)obj);
    props_clear(((GstOMXDec *)obj)->values, OMX_DEC_CLASS(obj)->n_props);
    G_OBJECT_CLASS(dec_parent_class)->finalize(obj);
}

/* The abstract base, GstOMXMTKVideoDec or GstOMXMTKAudioDec (class data: the kind) */
static void omx_dec_base_class_init(gpointer g_class, gpointer data)
{
    GObjectClass *gobject = G_OBJECT_CLASS(g_class);
    GstOMXDecClass *klass = g_class;
    dec_parent_class = g_type_class_peek_parent(g_class);
    gobject->set_property = omx_dec_set_property;
    gobject->get_property = omx_dec_get_property;
    gobject->finalize = omx_dec_finalize;
    if (GPOINTER_TO_INT(data) == OMX_VIDEO_DEC) {
        klass->props = vprops;
        klass->n_props = N_VPROPS;
        /* the stock action signal; there is no secure video path, so nothing is done */
        klass->svp_handle = svp_handle;
        g_signal_new("svp-handle", G_TYPE_FROM_CLASS(g_class), G_SIGNAL_RUN_LAST | G_SIGNAL_ACTION,
                     G_STRUCT_OFFSET(GstOMXDecClass, svp_handle), NULL, NULL,
                     g_cclosure_marshal_VOID__ULONG, G_TYPE_NONE, 1, G_TYPE_ULONG);
    } else {
        klass->props = aprops;
        klass->n_props = N_APROPS;
    }
    props_install(gobject, klass->props, klass->n_props);
}

/* A class of omx_classes[] (class data: its entry) */
static void omx_dec_class_init(gpointer g_class, gpointer data)
{
    GstElementClass *element = GST_ELEMENT_CLASS(g_class);
    GstOMXDecClass *klass = g_class;
    const struct omx_class *c = data;
    klass->omx = c;
    gst_element_class_add_pad_template(element,
                                       gst_pad_template_new("sink", GST_PAD_SINK, GST_PAD_ALWAYS,
                                                            gst_caps_from_string(c->sink_caps)));
    gst_element_class_add_pad_template(element,
                                       gst_pad_template_new("src", GST_PAD_SRC, GST_PAD_ALWAYS,
                                                            gst_caps_from_string(c->src_caps)));
    gst_element_class_set_metadata(element, c->long_name,
                                   c->kind == OMX_VIDEO_DEC ? "Codec/Decoder/Video"
                                                            : "Codec/Decoder/Audio",
                                   c->description, c->author);
}

static void omx_dec_init(GTypeInstance *instance, gpointer g_class)
{
    GstOMXDec *self = (GstOMXDec *)instance;
    GstOMXDecClass *klass = g_class;
    GstElementClass *element = g_class;
    props_init(self->values, klass->props, klass->n_props);
    es_dec_init((struct es_dec_element *)self, gst_element_class_get_pad_template(element, "sink"),
                gst_element_class_get_pad_template(element, "src"),
                klass->omx->kind == OMX_VIDEO_DEC ? video_raw_caps : audio_raw_caps);
    if (klass->omx->kind == OMX_VIDEO_DEC)
        es_dec_report_underrun((struct es_dec_element *)self); /* the sink's video-underrun */
    else
        es_dec_length_prefix((struct es_dec_element *)self, 4); /* S16LE stereo frames */
}

static GType omx_dec_base_type(enum omx_kind kind)
{
    static gsize types[2];
    if (g_once_init_enter(&types[kind])) {
        GTypeInfo info = {sizeof(GstOMXDecClass),
                          NULL,
                          NULL,
                          omx_dec_base_class_init,
                          NULL,
                          GINT_TO_POINTER(kind),
                          sizeof(GstOMXDec),
                          0,
                          NULL,
                          NULL};
        GType t = g_type_register_static(
            GST_TYPE_ELEMENT, kind == OMX_VIDEO_DEC ? "GstOMXMTKVideoDec" : "GstOMXMTKAudioDec",
            &info, G_TYPE_FLAG_ABSTRACT);
        g_once_init_leave(&types[kind], t);
    }
    return types[kind];
}

/* ---- omxmtkvideosink, omxmtkaudiosink ---- */

/* As gst-inspect-1.0 lists GstOMXMTKVideoSink's after GstBaseSink's (current-pts read from the
 * stream being shown) */
enum {
    V_CURRENT_PTS = 1,
    V_THUMBNAIL_MODE,
    V_RENDER_MODE,
    V_ENLARGE_MAX_LATENESS,
    V_APP_TYPE,
    V_VSINK_ASYNC_HANDLING,
    V_VSINK_SYNC_ON_CLOCK,
    V_LOW_DELAY,
    V_CONSTANT_DELAY,
    V_END
};
static const struct prop_def vsink_props[V_END - 1] = {
    {"current-pts", "The current presentation PTS", G_TYPE_INT64, 0, NULL, R},
    {"thumbnail-mode", "capture the thumbnail of video", G_TYPE_BOOLEAN, 0, NULL, W},
    {"render-mode", "video render mode", G_TYPE_INT, 0, NULL, W, NULL, 0, G_MAXINT, TRUE},
    {"enlarge-max-lateness", "Config video sink to enlarge max lateness", G_TYPE_BOOLEAN, 0},
    {"app-type", "cache app tpye set by app", G_TYPE_STRING, 0},
    {"vsink-async-handling", "set videosink to async mode", G_TYPE_BOOLEAN, 0, NULL, W},
    {"vsink-sync-on-clock", "set videosink's sync mode", G_TYPE_BOOLEAN, 1, NULL, W},
    {"low-delay", "set videosink to low delay mode", G_TYPE_BOOLEAN, 0, NULL, W},
    {"constant-delay", "constant delay for frame buffer count", G_TYPE_UINT, 1, NULL, W},
};
/* GstOMXMTKAudioSink's */
enum {
    A_CURRENT_PTS = 1,
    A_SERVERSIDE_TRICKPLAY,
    A_RENDER_MODE,
    A_SWITCH_TRACK,
    A_RESOURCE_INFO,
    A_APP_TYPE,
    A_NODELAY,
    A_NODELAY_MODE,
    A_NODELAY_SKIP,
    A_NODELAY_FAST,
    A_NODELAY_RECOVER,
    A_NODELAY_FAST_FREQ,
    A_END
};
static const struct prop_def asink_props[A_END - 1] = {
    {"current-pts", "The current presentation PTS", G_TYPE_INT64, 0, NULL, R},
    {"serverside-trickplay", "Configure pipeline to server side trick mode", G_TYPE_BOOLEAN, 0},
    {"render-mode", "render mode of omxmtkaudiosink: fake or real render", G_TYPE_UINT, 0},
    {"switch-track", "If the audio is switching track", G_TYPE_BOOLEAN, 0, NULL, W},
    {"resource-info", "resource information", PROP_STRUCTURE, 0},
    {"app-type", "cache app type set by app", G_TYPE_STRING, 0},
    {"nodelay", "(Set) set no-delay Mode(enable or disable)", G_TYPE_BOOLEAN, 0, NULL, W},
    {"nodelay-mode", "(Set) nodelay Mode (0: CONT, 1: SKIP, 2: HYBRID)", G_TYPE_UINT, 0, NULL, W},
    {"nodelay-skip", "This value can be optimized for the special platform", G_TYPE_UINT, 450000000,
     NULL, W},
    {"nodelay-fast", "This value can be optimized for the special platform", G_TYPE_UINT, 300000000,
     NULL, W},
    {"nodelay-recover", "This value can be optimized for the special platform", G_TYPE_UINT,
     150000000, NULL, W},
    {"nodelay-fast-freq", "This value can be optimized for the special platform", G_TYPE_UINT,
     10158, NULL, W},
};
#define N_SPROPS                                                                                   \
    (G_N_ELEMENTS(asink_props) > G_N_ELEMENTS(vsink_props) ? G_N_ELEMENTS(asink_props)             \
                                                           : G_N_ELEMENTS(vsink_props))

typedef struct {
    EsSink parent;
    GValue values[N_SPROPS];
} GstOMXMTKSink;
typedef struct {
    EsSinkClass parent_class;
    const struct prop_def *props;
    guint n_props;
    void (*underrun)(GstOMXMTKSink *self);
} GstOMXMTKSinkClass;
#define MTK_SINK_CLASS(obj) ((GstOMXMTKSinkClass *)G_OBJECT_GET_CLASS(obj))

static GstElementClass *sink_parent_class;

/* 3D_Type's "2d" in W15's libplayerAPIs numbering (as W15U's mvsink) */
#define VIDEO_2D 0u

/* The video's parameters for libpf: LG's "media-info" application message, as W15U's mvsink
 * posts it (the same beehive libpf handles it by its "type", 1: video, to the stream's track). */
static void post_info(EsSink *self)
{
    struct stream_info *i = &self->info;
    gchar *stream_id = gst_pad_get_stream_id(GST_BASE_SINK_PAD(self));
    GstStructure *media = gst_structure_new(
        "media-info", "stream-id", G_TYPE_STRING, stream_id, "type", G_TYPE_INT, 1, "codec",
        G_TYPE_STRING, i->codec, "width", G_TYPE_INT, (gint)i->width, "height", G_TYPE_INT,
        (gint)i->height, "framerate", GST_TYPE_FRACTION, i->fps_n, i->fps_n > 0 ? i->fps_d : 1,
        "3D_Type", G_TYPE_UINT, VIDEO_2D, "PAR_Width", G_TYPE_UINT, i->par_n, "PAR_Height",
        G_TYPE_UINT, i->par_d, "Scan_Type", G_TYPE_UINT, (guint)i->scan_type, NULL);
    syslog(LOG_INFO,
           "omxmtkvideosink: media-info channel %d %s (%s) %ux%u framerate=%d/%d par=%u:%u "
           "scan=%d stream-id=%s",
           self->channel, self->mime, i->codec, i->width, i->height, i->fps_n, i->fps_d, i->par_n,
           i->par_d, i->scan_type, stream_id ? stream_id : "-");
    g_free(stream_id);
    gst_element_post_message(GST_ELEMENT(self),
                             gst_message_new_application(GST_OBJECT(self), media));
}

static void mtk_sink_set_property(GObject *obj, guint id, const GValue *value, GParamSpec *spec)
{
    GstOMXMTKSink *self = (GstOMXMTKSink *)obj;
    GstOMXMTKSinkClass *klass = MTK_SINK_CLASS(obj);
    if (id < 1 || id > klass->n_props) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(value, &self->values[id - 1]);
    GST_OBJECT_UNLOCK(self);
    /* the audio sink's only: the stock video sink has no resource-info */
    if (!strcmp(spec->name, "resource-info"))
        es_sink_resource_info(ES_SINK(self), value, "audio-port");
}

static void mtk_sink_get_property(GObject *obj, guint id, GValue *value, GParamSpec *spec)
{
    GstOMXMTKSink *self = (GstOMXMTKSink *)obj;
    GstOMXMTKSinkClass *klass = MTK_SINK_CLASS(obj);
    if (id < 1 || id > klass->n_props) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    if (!strcmp(spec->name, "current-pts")) {
        g_value_set_int64(value, (gint64)es_sink_position(ES_SINK(self)));
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(&self->values[id - 1], value);
    GST_OBJECT_UNLOCK(self);
}

static void mtk_sink_finalize(GObject *obj)
{
    props_clear(((GstOMXMTKSink *)obj)->values, MTK_SINK_CLASS(obj)->n_props);
    G_OBJECT_CLASS(sink_parent_class)->finalize(obj);
}

/* class data: the kind, WEBOS_MEDIA_VIDEO or WEBOS_MEDIA_AUDIO */
static void mtk_sink_class_init(gpointer g_class, gpointer data)
{
    GObjectClass *gobject = G_OBJECT_CLASS(g_class);
    GstElementClass *element = GST_ELEMENT_CLASS(g_class);
    GstOMXMTKSinkClass *klass = g_class;
    gboolean video = GPOINTER_TO_UINT(data) == WEBOS_MEDIA_VIDEO;
    sink_parent_class = g_type_class_peek_parent(g_class);
    gobject->set_property = mtk_sink_set_property;
    gobject->get_property = mtk_sink_get_property;
    gobject->finalize = mtk_sink_finalize;
    klass->props = video ? vsink_props : asink_props;
    klass->n_props = video ? G_N_ELEMENTS(vsink_props) : G_N_ELEMENTS(asink_props);
    props_install(gobject, klass->props, klass->n_props);
    klass->parent_class.kind = GPOINTER_TO_UINT(data);
    if (video)
        klass->parent_class.post_info = post_info;
    g_signal_new(video ? "video-underrun" : "audio-underrun", G_TYPE_FROM_CLASS(g_class),
                 G_SIGNAL_RUN_LAST, G_STRUCT_OFFSET(GstOMXMTKSinkClass, underrun), NULL, NULL,
                 g_cclosure_marshal_VOID__VOID, G_TYPE_NONE, 0);
    gst_element_class_add_pad_template(
        element,
        gst_pad_template_new(
            "sink", GST_PAD_SINK, GST_PAD_ALWAYS,
            gst_caps_from_string(video ? "video/x-raw, framerate=[ 0/1, 2147483647/1 ], "
                                         "width=[ 1, 2147483647 ], height=[ 1, 2147483647 ]"
                                       : "audio/x-raw, format={ S16LE }, rate=[ 1, 2147483647 ], "
                                         "channels=[ 1, 2147483647 ]")));
    if (video)
        gst_element_class_set_metadata(
            element, "MTK's video sink", "Sink/Video",
            "Drops/duplicates/adjusts timestamps on video frames to make a perfect stream",
            "Caoping Hu <caoping.hu@mediatek.com>");
    else
        gst_element_class_set_metadata(element, "MTK's audio sink", "Sink/Audio",
                                       "Output audio data using OSS control",
                                       "Sunman Chang <sunman.chang@mediatek.com>");
}

static void mtk_sink_init(GTypeInstance *instance, gpointer g_class)
{
    GstOMXMTKSinkClass *klass = g_class;
    props_init(((GstOMXMTKSink *)instance)->values, klass->props, klass->n_props);
}

static GType sink_type(const char *type_name, guint32 kind)
{
    GType t = g_type_from_name(type_name);
    if (!t) {
        GTypeInfo info = {sizeof(GstOMXMTKSinkClass),
                          NULL,
                          NULL,
                          mtk_sink_class_init,
                          NULL,
                          GUINT_TO_POINTER(kind),
                          sizeof(GstOMXMTKSink),
                          0,
                          mtk_sink_init,
                          NULL};
        t = g_type_register_static(es_sink_get_type(), type_name, &info, 0);
    }
    return t;
}

static GType factory_type(const gchar *factory, const gchar *type_name)
{
    if (!strcmp(type_name, "GstOMXMTKVideoSink"))
        return sink_type(type_name, WEBOS_MEDIA_VIDEO);
    if (!strcmp(type_name, "GstOMXMTKAudioSink"))
        return sink_type(type_name, WEBOS_MEDIA_AUDIO);
    for (guint i = 0; i < G_N_ELEMENTS(omx_classes); i++) {
        const struct omx_class *c = &omx_classes[i];
        GType t;
        if (strcmp(c->type_name, type_name))
            continue;
        t = g_type_from_name(c->type_name);
        if (!t) {
            GTypeInfo info = {sizeof(GstOMXDecClass),
                              NULL,
                              NULL,
                              omx_dec_class_init,
                              NULL,
                              c,
                              sizeof(GstOMXDec),
                              0,
                              omx_dec_init,
                              NULL};
            t = g_type_register_static(omx_dec_base_type(c->kind), c->type_name, &info, 0);
        }
        return t;
    }
    return 0;
}

static gboolean plugin_init(GstPlugin *plugin)
{
    GST_DEBUG_CATEGORY_INIT(omx_debug, "omx", 0, "MediaTek's gst-omx (emulator)");
    omx_conf_register(plugin, NULL, NULL, factory_type, NULL, NULL);
    return TRUE;
}

#define PACKAGE "beanjar"
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, omx,
                  "MediaTek's GStreamer OpenMAX plug-ins for the emulator", plugin_init, "1.2.0",
                  "LGPL", PACKAGE, "Beanjar")
