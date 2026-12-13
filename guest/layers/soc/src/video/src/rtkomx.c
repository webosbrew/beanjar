// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* libgstomx.so: Realtek's gst-omx plugin (W16P, W17P, W19P, W20L, W21P) for the emulator.
 *
 * The stock plugin wraps the OpenMAX components omx_vdec and omx_adec (libomx_core.so over
 * Realtek's video and audio CPUs through librpccore): one factory per section of
 * /etc/xdg/gstomx.conf, named after the section, of the class its type-name names, at its rank.
 * Its video decoders hand dvovideosink pictures in DVO memory (video/x-raw(memory:dvo), NV12, with
 * physical addresses in a GstDvoBufferMeta), its audio decoders PCM to rtkalsasink. playbin3's
 * decodebin3 reaches them through LG's decproxy.
 *
 * Here the factories are registered the same way, from the same file (omxconf.c), with the stock
 * classes' metadata and pad templates (stock.h: the stock plugin of the chip's gst_stock, each
 * class by its type-name) and properties (rtkomxprops.h; the stock classes have no signals), and
 * nothing is decoded: the decoders pass the compressed stream through
 * under raw caps of their src template that name the stream's own (esdec.c):
 * video/x-raw(memory:dvo) NV12 of the stream's size for video, S16LE 48 kHz stereo for audio. The
 * buffers are the stream's, in ordinary memory, without a DVO meta: only our dvovideosink and
 * rtkalsasink (dvosink.c, rtkalsa.c) take them, and send them to the host, which picks the
 * decoder by the stream's caps; a format it cannot decode (AC-4, MPEG-H, IAMF, AVS2) is declared as
 * the stock class declares it, as the target's capabilities say (format.<name>). A section whose
 * type-name the stock plugin has no class for (ponytail's omxwmadec) registers nothing, as there.
 * RTK_REL is the release: 16, 17, 19, 20 or 21. The later releases (number1 and on, built as 21)
 * add decoder factories under their earlier names (dec_bin_register). W16P's and W17P's
 * gst-omx 1.2.0 names the DVO memory "memory:directvo", and its GstOMXVideoDec has a signal,
 * "svp-handle" (a gulong), which libpf connects to; there is no secure video path here, so it is
 * never emitted.
 *
 * RTK_OMX_SPLIT builds the video half alone, as its own plugin "emuomx" (libgstemuomx.so, beside
 * the stock libgstomx.so, which then serves the audio decoders over Realtek's audio CPU: the
 * stockaudio layer, guest/layers/stockaudio): only the sections of component-name omx_vdec, from a
 * conf of its own (RTK_OMX_SPLIT_CONF_DIR/gstomx.conf, which that layer writes at boot from the
 * stock gstomx.conf, in a directory that native apps' jails mount as well), and every type name of
 * ours prefixed "Emu" (GstEmuOMXVideoDec, GstEmuOMXH264Dec, ...), so that both plugins load into
 * one process. The factory names stay the stock ones: the stock plugin's conf, /etc/xdg/gstomx.conf
 * there, has only the audio sections; with the video ones in it, the stock plugin would register
 * its own video decoders over ours whenever it is loaded after ours. */
#include <gst/gst.h>
#include <string.h>
#include <syslog.h>
#include "props.h"
#include "esdec.h"
#include "streaminfo.h"
#include "omxconf.h"
#include "stock.h"

GST_DEBUG_CATEGORY_STATIC(omx_debug);
#define GST_CAT_DEFAULT omx_debug

#ifndef RTK_REL
#error "RTK_REL: 16, 17, 19, 20 or 21"
#endif

#if RTK_REL <= 17
#define DVO_MEMORY "memory:directvo"
#else
#define DVO_MEMORY "memory:dvo"
#endif

enum omx_kind { OMX_VIDEO_DEC, OMX_AUDIO_DEC };

#ifdef RTK_OMX_SPLIT
#define TYPE_PREFIX "Emu"
#ifndef RTK_OMX_SPLIT_CONF_DIR
#error "RTK_OMX_SPLIT_CONF_DIR: the directory of the split plugin's own gstomx.conf"
#endif
#else
#define TYPE_PREFIX ""
#endif

/* Our GType's name for a stock one ("GstOMXH264Dec" -> "GstEmuOMXH264Dec" when split); g_free */
static gchar *own_type_name(const gchar *stock)
{
    if (!*TYPE_PREFIX || !g_str_has_prefix(stock, "Gst"))
        return g_strdup(stock);
    return g_strdup_printf("Gst%s%s", TYPE_PREFIX, stock + 3);
}

/* A stock class's kind: a video decoder gives video */
static enum omx_kind stock_kind(const struct stock_factory *f)
{
    const struct stock_template *src = stock_template(f, GST_PAD_SRC);
    return src && g_str_has_prefix(src->caps, "video/") ? OMX_VIDEO_DEC : OMX_AUDIO_DEC;
}

#define R G_PARAM_READABLE
#define W G_PARAM_WRITABLE
/* The properties of GstOMXVideoDec and GstOMXAudioDec (after GstVideoDecoder's and
 * GstAudioDecoder's own), as gst-inspect-1.0 lists the stock ones: vprops[], aprops[] */
#include "rtkomxprops.h"
#define N_VPROPS G_N_ELEMENTS(vprops)
#define N_APROPS G_N_ELEMENTS(aprops)
#define N_DPROPS                                                                                   \
    (G_N_ELEMENTS(vprops) > G_N_ELEMENTS(aprops) ? G_N_ELEMENTS(vprops) : G_N_ELEMENTS(aprops))

typedef struct {
    GstElement parent;
    struct es_dec dec; /* first after the parent: esdec.c */
    GValue values[N_DPROPS];
} GstOMXDec;
typedef struct {
    GstElementClass parent_class;
    enum omx_kind kind;
    const struct prop_def *props;
    guint n_props;
} GstOMXDecClass;
#define OMX_DEC_CLASS(obj) ((GstOMXDecClass *)G_OBJECT_GET_CLASS(obj))

static GstElementClass *dec_parent_class;

/* The video envelope: Realtek's decoder output, NV12 in DVO memory, of the stream's size and
 * rate (the sink takes the stream from ES_CAPS_FIELD). LG's decbridge (decproxy) wants a format,
 * width and height in raw video caps. */
static GstCaps *video_raw_caps(GstElement *element, GstCaps *es)
{
    struct stream_info info;
    GstCaps *caps;
    stream_info_from_caps(&info, es);
    if (info.width < 16 || info.height < 16)
        syslog(LOG_WARNING,
               "%s: no size in the stream's caps: 1920x1080 in the decoder's caps until the sink "
               "finds the real one",
               GST_OBJECT_NAME(element));
    caps = gst_caps_new_simple(
        "video/x-raw", "format", G_TYPE_STRING, "NV12", "width", G_TYPE_INT,
        info.width >= 16 ? (gint)info.width : 1920, "height", G_TYPE_INT,
        info.height >= 16 ? (gint)info.height : 1080, "framerate", GST_TYPE_FRACTION,
        info.fps_n > 0 ? info.fps_n : 0, info.fps_n > 0 ? info.fps_d : 1, "pixel-aspect-ratio",
        GST_TYPE_FRACTION, (gint)(info.par_n ? info.par_n : 1), (gint)(info.par_d ? info.par_d : 1),
        "interlace-mode", G_TYPE_STRING,
        info.scan_type == SCAN_INTERLACED ? "interleaved" : "progressive", NULL);
    gst_caps_set_features(caps, 0, gst_caps_features_new(DVO_MEMORY, NULL));
    return caps;
}

/* The audio envelope: what rtkalsasink takes as PCM; the stream's own rate and channels are in
 * ES_CAPS_FIELD. */
static GstCaps *audio_raw_caps(GstElement *element, GstCaps *es)
{
    return gst_caps_new_simple("audio/x-raw", "format", G_TYPE_STRING, "S16LE", "layout",
                               G_TYPE_STRING, "interleaved", "rate", G_TYPE_INT, 48000, "channels",
                               G_TYPE_INT, 2, NULL);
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

static void omx_dec_finalize(GObject *obj)
{
    es_dec_clear((struct es_dec_element *)obj);
    props_clear(((GstOMXDec *)obj)->values, OMX_DEC_CLASS(obj)->n_props);
    G_OBJECT_CLASS(dec_parent_class)->finalize(obj);
}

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
#if RTK_REL <= 17
        g_signal_new("svp-handle", G_TYPE_FROM_CLASS(g_class), G_SIGNAL_RUN_LAST, 0, NULL, NULL,
                     g_cclosure_marshal_VOID__ULONG, G_TYPE_NONE, 1, G_TYPE_ULONG);
#endif
    } else {
        klass->props = aprops;
        klass->n_props = N_APROPS;
    }
    props_install(gobject, klass->props, klass->n_props);
}

/* A stock class (class data: a stock factory of it) */
static void omx_dec_class_init(gpointer g_class, gpointer data)
{
    GstOMXDecClass *klass = g_class;
    klass->kind = stock_kind(data);
    stock_class_init(GST_ELEMENT_CLASS(g_class), data);
}

static void omx_dec_init(GTypeInstance *instance, gpointer g_class)
{
    GstOMXDec *self = (GstOMXDec *)instance;
    GstOMXDecClass *klass = g_class;
    GstElementClass *element = g_class;
    props_init(self->values, klass->props, klass->n_props);
    es_dec_init((struct es_dec_element *)self, gst_element_class_get_pad_template(element, "sink"),
                gst_element_class_get_pad_template(element, "src"),
                klass->kind == OMX_VIDEO_DEC ? video_raw_caps : audio_raw_caps);
    /* starvation: video-underrun from the sink (essink.c) */
    if (klass->kind == OMX_VIDEO_DEC)
        es_dec_report_underrun((struct es_dec_element *)self);
    /* Something between the decoder and the sink (in decproxy's or playsink's part of the graph,
     * measured on W19P) cuts every buffer under these S16LE stereo caps down to whole frames of
     * 4 bytes: the AAC frames lost their last bytes. */
    else
        es_dec_length_prefix((struct es_dec_element *)self, 4);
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
        GType t = g_type_register_static(GST_TYPE_ELEMENT,
                                         kind == OMX_VIDEO_DEC ? "Gst" TYPE_PREFIX "OMXVideoDec"
                                                               : "Gst" TYPE_PREFIX "OMXAudioDec",
                                         &info, G_TYPE_FLAG_ABSTRACT);
        g_once_init_leave(&types[kind], t);
    }
    return types[kind];
}

/* A factory's own class: the stock factory's templates and metadata, which gst-omx takes per
 * factory where its gstomx.conf section gives them (sink-template-caps) */
static void factory_init(gpointer klass, const gchar *factory)
{
    const struct stock_factory *f = stock_factory(factory);
    if (f)
        stock_class_init(GST_ELEMENT_CLASS(klass), f);
}

/* The class of a gstomx.conf type-name, from the stock plugin's factories of it; 0 where the stock
 * plugin has none */
static GType factory_type(const gchar *factory, const gchar *type_name)
{
    const struct stock_factory *f = stock_factory_of_type(type_name);
    gchar *own;
    GType t;
    if (!f)
        return 0;
    own = own_type_name(type_name);
    t = g_type_from_name(own);
    if (!t) {
        GTypeInfo info = {
            sizeof(GstOMXDecClass), NULL, NULL, omx_dec_class_init, NULL, f, sizeof(GstOMXDec), 0,
            omx_dec_init,           NULL};
        t = g_type_register_static(omx_dec_base_type(stock_kind(f)), own, &info, 0);
    }
    g_free(own);
    return t;
}

/* The decoder bins of Realtek's later gst-omx (number1 and later releases:
 * gst_omx_dec_bin_register, which calls gst_rtk_codec_bin_register in libgstrtkcodec-1.0). Their
 * gstomx.conf names each section "omx<codec>dec1", at rank 0, and for each section the pattern
 * "(omx(.+)dec)1" matches whose component-name is omx_vdec or omx_adec the plugin registers a bin
 * "omx<codec>dec" of type "GstOMX<Codec>DecBin" around the section's decoder, at primary + 1 (257),
 * or at none (0) if the name holds "auto". LG's decproxy picks only decoders at marginal or above,
 * so these are what it finds. Here the factory is a subtype of the section's decoder under the
 * stock name, rank, type name, metadata and templates (stock.h), where the stock plugin has it. The
 * sections of the earlier releases ("omxh264dec") do not match: nothing is added. */
static void dec_bin_register(GstPlugin *plugin, GKeyFile *conf, const gchar *section, GType type)
{
    GRegex *re = g_regex_new("(omx(.+)dec)1", 0, 0, NULL);
    GMatchInfo *m = NULL;
    if (g_regex_match(re, section, 0, &m)) {
        gchar *component = g_key_file_get_string(conf, section, "component-name", NULL);
        gchar *name = g_match_info_fetch(m, 1), *codec = g_match_info_fetch(m, 2);
        gchar *type_name =
            g_strdup_printf("GstOMX%c%sDecBin", g_ascii_toupper(codec[0]), codec + 1);
        const struct stock_factory *f = stock_factory(name);
        if ((!g_strcmp0(component, "omx_vdec") || !g_strcmp0(component, "omx_adec")) && f &&
            !strcmp(f->type_name, type_name)) {
            gchar *own = own_type_name(type_name);
            GType t = g_type_from_name(own);
            if (!t) {
                GTypeQuery q;
                g_type_query(type, &q);
                const GTypeInfo info = {
                    .class_size = q.class_size,
                    .class_init = stock_subclass_init,
                    .class_data = f,
                    .instance_size = q.instance_size,
                };
                t = g_type_register_static(type, own, &info, 0);
            }
            g_free(own);
            gst_element_register(plugin, name, f->rank, t);
        }
        g_free(type_name);
        g_free(codec);
        g_free(name);
        g_free(component);
    }
    g_match_info_free(m);
    g_regex_unref(re);
}

static gboolean plugin_init(GstPlugin *plugin)
{
#ifdef RTK_OMX_SPLIT
    GST_DEBUG_CATEGORY_INIT(omx_debug, "emuomx", 0, "Realtek's gst-omx video (emulator)");
    omx_conf_register(plugin, RTK_OMX_SPLIT_CONF_DIR, "omx_vdec", factory_type, factory_init,
                      dec_bin_register);
#else
    GST_DEBUG_CATEGORY_INIT(omx_debug, "omx", 0, "Realtek's gst-omx (emulator)");
    omx_conf_register(plugin, NULL, NULL, factory_type, factory_init, dec_bin_register);
#endif
    return TRUE;
}

#define PACKAGE "beanjar"
#ifdef RTK_OMX_SPLIT
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, emuomx,
                  "Realtek's GStreamer OpenMAX video plug-ins for the emulator", plugin_init,
                  "1.0.0", "LGPL", PACKAGE, "Beanjar")
#else
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, omx,
                  "Realtek's GStreamer OpenMAX plug-ins for the emulator", plugin_init, "1.0.0",
                  "LGPL", PACKAGE, "Beanjar")
#endif
