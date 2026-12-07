// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* LG's audio decoders for the emulator: W17H's GstADec ("audio_dec", libgstaudiodec-1.0.so, plugin
 * lg_audio_dec) and the per-codec decoders of the later LX plugins.
 *
 * The stock elements decode on the SoC's audio DSP into PCM for the audio sink; playbin3's
 * decodebin3 reaches them through LG's decproxy (gstcool.conf ranks them 290), libpf links them
 * decoder -> queue -> sink for MSE. These keep their surface (factory names, ranks and metadata,
 * pad templates, properties) and decode nothing: the compressed buffers go on to the sink unchanged
 * under raw caps that name the stream's own (esdec.c), and the sink (audiosink.c) sends them to the
 * host, which picks the decoder by those caps. Every factory of the stock plugin of the chip's
 * gst_stock is registered (stock.h): a format the host cannot decode (AC-4, MPEG-H, IAMF) is
 * declared as the stock decoder declares it and stays silent at the host, as the target's
 * capabilities say (format.<name>), where a missing factory would make decproxy put in its fake
 * decoder.
 *
 * The plugins: M16P's lg_audio_dec (audio_dec and ac4_dec); W18H's (LX_AUDIO_NEW:
 * libgstaudiodec_new-1.0.so, plugin lg_audio_dec_new, beside M16P's) one factory per codec, each
 * its own type with GstADec's properties, which W18H's gstcool.conf ranks 290 and audio_dec 0;
 * W19H's, W19O's and W19K's (LX_AUDIO_LX with LX_AUDIO_NEW: libgstlxaudiodec.so, plugin
 * lxaudiodec) the same under the LX names; and the modern LX plugin (lgaudiodec; W21K kisscurl's,
 * LX_REL kisscurl, lxaudiodec), whose properties and signals follow LX_REL (gst-inspect of each)
 * and keep dts-seamless where the audio build keeps DTS (LX_DTS). */
#include <gst/gst.h>
#include <string.h>
#include <syslog.h>
#include "props.h"
#include "esdec.h"
#include "stock.h"

GST_DEBUG_CATEGORY_STATIC(audiodec_debug);
#define GST_CAT_DEFAULT audiodec_debug

#ifdef LX_AUDIO_NEW
/* M16P's audio_dec, in the same process, has its own abstract type: this plugin's is another */
#define GstADecBase      GstADecNewBase
#define GstADecBaseClass GstADecNewBaseClass
#endif

#define R G_PARAM_READABLE
#define W G_PARAM_WRITABLE
/* As gst-inspect-1.0 lists GstADec's (W17H, under qemu-user). */
#ifdef O22N2_MEDIA
#include "o22n2-aac_audiodec-props.h"
#else
enum {
    P_DECODED_SIZE = 1,
    P_UNDECODED_SIZE,
    P_SERVERSIDE_TRICKPLAY,
    P_APP_TYPE,
    P_RESOURCE_INFO,
    P_INDEX,
    P_SEAMLESS,
    P_MPEG_DASH,
    P_DTS_SEAMLESS,
    P_PLAY_SPEED,
    P_DUAL_MONO,
    P_VERSION,
    N_PROPS = P_VERSION
};
static const struct prop_def props[N_PROPS] = {
    {"decoded-size", "Decoded Data Length", G_TYPE_UINT64, 0, NULL, R},
    {"undecoded-size", "UnDecoded Data Length", G_TYPE_UINT64, 0, NULL, R},
    {"serverside-trickplay", "Set server's trick play mode", G_TYPE_BOOLEAN, 0},
    {"app-type", "Set application type", G_TYPE_STRING, 0},
    {"resource-info", "Set the port of audio resource", PROP_STRUCTURE, 0, NULL, W},
    {"index", "Index of audio resource", G_TYPE_UINT, 0xffffffff},
    {"seamless", "Seamless audio change", G_TYPE_BOOLEAN, 0},
    {"mpeg-dash", "MPEG-DASH player", G_TYPE_BOOLEAN, 0},
    {"dts-seamless", "Digital Delivery Parser of DTS-M6", G_TYPE_BOOLEAN, 0},
    {"play-speed", "Play Speed", G_TYPE_INT, 1000},
    {"dual-mono", "Audio output mode of decoder element (Dual mono)", G_TYPE_UINT, 1},
#ifdef LX_AUDIO_NEW
    {"version", "Version of audio decoder element", G_TYPE_STRING, 0, "v1.00.00-2017.10.13", R},
#else
    {"version", "Version of audio decoder element", G_TYPE_STRING, 0, "v1.00.00-2018.03.29", R},
#endif
};
#endif

/* The abstract decoder: the stock type names are its subtypes' (stock_register) */
typedef struct {
    GstElement parent;
    struct es_dec dec; /* first after the parent: esdec.c */
    GValue values[N_PROPS];
} GstADecBase;
typedef struct {
    GstElementClass parent_class;
} GstADecBaseClass;
typedef GstADecBase GstADec;

static GType gst_adec_get_type(void);
G_DEFINE_ABSTRACT_TYPE(GstADecBase, gst_adec, GST_TYPE_ELEMENT)

/* Raw caps for the stream (the sink sends the stream's own caps, ES_CAPS_FIELD; these only have
 * to be fixed): its rate and channels where the caps have them. */
static GstCaps *raw_caps(GstElement *element, GstCaps *es)
{
    gint rate = 0, channels = 0;
    if (gst_caps_get_size(es)) {
        const GstStructure *s = gst_caps_get_structure(es, 0);
        gst_structure_get_int(s, "rate", &rate);
        gst_structure_get_int(s, "channels", &channels);
    }
    return gst_caps_new_simple("audio/x-raw", "format", G_TYPE_STRING, "S16LE", "layout",
                               G_TYPE_STRING, "interleaved", "rate", G_TYPE_INT,
                               rate > 0 && rate <= 384000 ? rate : 48000, "channels", G_TYPE_INT,
                               channels > 0 && channels <= 8 ? channels : 2, NULL);
}

static void gst_adec_set_property(GObject *obj, guint id, const GValue *value, GParamSpec *spec)
{
    GstADec *self = (GstADec *)obj;
    if (id < 1 || id > N_PROPS) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    GST_OBJECT_LOCK(self);
    g_value_copy(value, &self->values[id - 1]);
    GST_OBJECT_UNLOCK(self);
    GST_DEBUG_OBJECT(self, "%s set", spec->name);
}

static void gst_adec_get_property(GObject *obj, guint id, GValue *value, GParamSpec *spec)
{
    GstADec *self = (GstADec *)obj;
    if (id < 1 || id > N_PROPS) {
        G_OBJECT_WARN_INVALID_PROPERTY_ID(obj, id, spec);
        return;
    }
    GST_OBJECT_LOCK(self);
    if (id == P_DECODED_SIZE || id == P_UNDECODED_SIZE)
        g_value_set_uint64(value, 0); /* nothing waits in a decoder */
    else
        g_value_copy(&self->values[id - 1], value);
    GST_OBJECT_UNLOCK(self);
}

static void gst_adec_finalize(GObject *obj)
{
    es_dec_clear((struct es_dec_element *)obj);
    props_clear(((GstADec *)obj)->values, N_PROPS);
    G_OBJECT_CLASS(gst_adec_parent_class)->finalize(obj);
}

static void gst_adec_class_init(GstADecBaseClass *klass)
{
    GObjectClass *gobject = G_OBJECT_CLASS(klass);
    gobject->set_property = gst_adec_set_property;
    gobject->get_property = gst_adec_get_property;
    gobject->finalize = gst_adec_finalize;
    props_install(gobject, props, N_PROPS);
#if defined(O22N2_MEDIA) && LX_REL >= WEBOS_MULLET
    g_signal_new("dialog-enhancement-limit-change", G_TYPE_FROM_CLASS(klass), G_SIGNAL_RUN_LAST, 0,
                 NULL, NULL, g_cclosure_marshal_VOID__VOID, G_TYPE_NONE, 0);
#endif
}

static void gst_adec_init(GstADec *self)
{
    props_init(self->values, props, N_PROPS);
}

/* A factory's instance: the pads from its own class (during the base's init the instance has the
 * base's) */
static void gst_adec_codec_init(GTypeInstance *instance, gpointer klass)
{
    es_dec_init((struct es_dec_element *)instance,
                gst_element_class_get_pad_template(klass, "sink"),
                gst_element_class_get_pad_template(klass, "src"), raw_caps);
}

/* Every decoder of the stock plugin (stock.h), at its stock rank; gstcool.conf raises them to 290
 */
static gboolean plugin_init(GstPlugin *plugin)
{
    GST_DEBUG_CATEGORY_INIT(audiodec_debug, "audio_dec", 0, "audio decoder (emulator)");
    for (guint i = 0; i < G_N_ELEMENTS(stock_factories); i++)
        if (!stock_register(plugin, &stock_factories[i], gst_adec_get_type(), gst_adec_codec_init))
            return FALSE;
    return TRUE;
}

#define PACKAGE "beanjar"
#ifdef LX_AUDIO_LX
#define AUDIO_PLUGIN lxaudiodec
#elif defined(LX_AUDIO_NEW)
#define AUDIO_PLUGIN lg_audio_dec_new
#elif defined(O22N2_MEDIA) && LX_REL == WEBOS_KISSCURL
#define AUDIO_PLUGIN lxaudiodec
#elif defined(O22N2_MEDIA)
#define AUDIO_PLUGIN lgaudiodec
#else
#define AUDIO_PLUGIN lg_audio_dec
#endif
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, AUDIO_PLUGIN,
                  "LG's audio decoder for the emulator", plugin_init, "1.0", "LGPL", PACKAGE,
                  "Beanjar")
