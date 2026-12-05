// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* "audio_dec": W17H's GstADec (libgstaudiodec-1.0.so, plugin lg_audio_dec) for the emulator.
 *
 * The stock element decodes on LG1313's audio DSP into PCM for audio_sink; playbin3's
 * decodebin3 reaches it through LG's decproxy (gstcool.conf ranks it 290), libpf links it
 * decoder -> queue -> sink for MSE. This one keeps its surface (factory name and rank, pad
 * templates, properties) and decodes nothing: the compressed buffers go on to the sink
 * unchanged under raw caps that name the stream's own (esdec.c), and audio_sink (audiosink.c)
 * sends them to the host. The stock plugin's second factory, ac4_dec (AC-4), is left out: no
 * stream here has AC-4, and the host has no AC-4 decoder.
 *
 * The modern LX plugin (lgaudiodec) has one factory per codec, all with the same properties and
 * rank (W22O 43.21's gst-inspect). Those of the codecs the host decodes are here: AAC, AC-3 and
 * E-AC-3, Opus, Vorbis and FLAC; YouTube's VOD audio is Opus, its live audio AAC. The rest
 * (ADPCM, PCM, AC-4, AMR, MPEG-H, IAMF, WMA) are left out. The builds that keep DTS (LX_DTS: W24G
 * 33.31 and 43.21) have a thirteenth, dts_audiodec, which the host decodes too. W21K kisscurl's
 * (LX_REL 21, E60N's) is the same element under the older LX names: plugin lxaudiodec,
 * GstLxAudioDec* types, class Codec/Decoder/Audio/Hardware, no dialog-enhancement-limit-change
 * signal (gst-inspect of W21K 03.70.25 under qemu-arm).
 *
 * W18H's (LX_AUDIO_NEW: libgstaudiodec_new-1.0.so, plugin lg_audio_dec_new, beside M16P's
 * audio_dec) is the same per-codec scheme earlier: thirteen factories of rank primary, each its
 * own GstElement subclass (GstAacAudioDec, ...) with GstADec's properties; gstcool.conf ranks them
 * 290 and audio_dec 0, so W18H's pipelines decode only through these (gst-inspect of W18H
 * 05.50.70). The same codecs as the modern plugin's are here, DTS among them.
 *
 * W19H's, W19O's and W19K's (LX_AUDIO_LX with LX_AUDIO_NEW: libgstlxaudiodec.so, plugin
 * lxaudiodec, with no audio_dec beside it) are W18H's new elements under the LX names:
 * GstLxAudioDec* types (flac's GstLxFlacAudioDecFlac), rank secondary, the same properties and
 * version string; gstcool.conf ranks them 290 as on W18H (gst-inspect of W19H 05.50.00). */
#include <gst/gst.h>
#include <string.h>
#include <syslog.h>
#include "props.h"
#include "esdec.h"

GST_DEBUG_CATEGORY_STATIC(audiodec_debug);
#define GST_CAT_DEFAULT audiodec_debug

#if defined(O22N2_MEDIA) || defined(LX_AUDIO_NEW)
#define ADEC_FACTORIES /* one factory per codec, as subclasses of an abstract GstADec */
#endif
#ifdef LX_AUDIO_NEW
/* M16P's audio_dec, in the same process, has the GstADec type: this plugin's is another */
#define GstADec      GstADecNew
#define GstADecClass GstADecNewClass
#endif

/* The stock templates, verbatim */
#ifdef LX_AUDIO_NEW
#define ADEC_KLASS "Codec/Decoder/Audio"
#ifdef LX_AUDIO_LX
#define ADEC_TYPE(w18h, w19h) w19h
#else
#define ADEC_TYPE(w18h, w19h) w18h
#endif
static const struct adec_factory {
    const char *factory, *type, *longname, *description, *caps;
} factories[] = {
    {"aac_audiodec", ADEC_TYPE("GstAacAudioDec", "GstLxAudioDecAac"), "AAC audio decoder",
     "LG's AAC audio decoder element", "audio/mpeg"},
    {"ac3_audiodec", ADEC_TYPE("GstAc3AudioDec", "GstLxAudioDecAc3"), "AC3 audio decoder",
     "LG's AC3 audio decoder element", "audio/x-ac3; audio/x-eac3; audio/x-private1-ac3"},
    {"vorbis_audiodec", ADEC_TYPE("GstVorbisAudioDec", "GstLxAudioDecVorbis"),
     "VORBIS audio decoder", "LG's VORBIS audio decoder element", "audio/x-vorbis"},
    {"opus_audiodec", ADEC_TYPE("GstOpusAudioDec", "GstLxAudioDecOpus"), "OPUS audio decoder",
     "LG's OPUS audio decoder element", "audio/x-opus"},
    {"flac_audiodec", ADEC_TYPE("GstFlacAudioDec", "GstLxFlacAudioDecFlac"), "FLAC audio decoder",
     "LG's FLAC audio decoder element", "audio/x-flac"},
    {"dts_audiodec", ADEC_TYPE("GstDtsAudioDec", "GstLxAudioDecDts"), "DTS audio decoder",
     "LG's DTS audio decoder element",
     "audio/x-dts; audio/x-private1-dts; audio/x-dtsh; audio/x-dtse; audio/x-dtsl"},
};
#elif defined(O22N2_MEDIA)
/* The stock factories: name, GType name (which gives the element's default name), long-name
 * and sink template. aac_audiodec's is all of audio/mpeg, MP3 included (gst-inspect of W22O
 * 04.40, 13.30, 33.31 and 43.21): LG's decproxy finds no decoder for an MP3 stream otherwise and
 * puts in its fakeadec, so a web page's <audio> MP3 never reached the host. */
#if LX_REL == 21
#define ADEC_TYPE(lg, lx) lx
#define ADEC_KLASS        "Codec/Decoder/Audio/Hardware"
#else
#define ADEC_TYPE(lg, lx) lg
#define ADEC_KLASS        "Codec/Decoder/Audio"
#endif
static const struct adec_factory {
    const char *factory, *type, *longname, *description, *caps;
} factories[] = {
    {"aac_audiodec", ADEC_TYPE("GstLgAudioDecAac", "GstLxAudioDecAac"), "AAC audio decoder",
     "LG's AAC audio decoder element", "audio/mpeg"},
    {"ac3_audiodec", ADEC_TYPE("GstLgAudioDecAc3", "GstLxAudioDecAc3"), "AC3 audio decoder",
     "LG's AC3 audio decoder element", "audio/x-ac3; audio/x-eac3; audio/x-private1-ac3"},
    {"vorbis_audiodec", ADEC_TYPE("GstLgAudioDecVorbis", "GstLxAudioDecVorbis"),
     "VORBIS audio decoder", "LG's VORBIS audio decoder element", "audio/x-vorbis"},
    {"opus_audiodec", ADEC_TYPE("GstLgAudioDecOpus", "GstLxAudioDecOpus"), "OPUS audio decoder",
     "LG's OPUS audio decoder element", "audio/x-opus"},
    {"flac_audiodec", ADEC_TYPE("GstLgFlacAudioDecFlac", "GstLxFlacAudioDecFlac"),
     "FLAC audio decoder", "LG's FLAC audio decoder element", "audio/x-flac"},
#ifdef LX_DTS
    {"dts_audiodec", ADEC_TYPE("GstLgAudioDecDts", "GstLxAudioDecDts"), "DTS audio decoder",
     "LG's DTS audio decoder element",
     "audio/x-dts; audio/x-private1-dts; audio/x-dtsx; audio/x-dtsh; audio/x-dtse; audio/x-dtsl"},
#endif
};
#else
#define SINK_CAPS                                                                                  \
    "audio/mpeg; audio/mpeg-h; audio/x-dts; audio/x-private1-dts; audio/x-dtsh; "                  \
    "audio/x-dtse; audio/x-dtsl; audio/x-ac3; audio/x-eac3; audio/x-private1-ac3; audio/x-wma; "   \
    "audio/x-pn-realaudio; audio/x-lpcm-1; audio/x-lpcm; audio/x-private-lg-lpcm; "                \
    "audio/x-private1-lpcm; audio/x-private-ts-lpcm; audio/x-adpcm; audio/x-vorbis; audio/AMR; "   \
    "audio/AMR-WB; audio/x-flac; audio/x-mulaw; audio/x-alaw; audio/x-fd; "
#endif
#define SRC_CAPS                                                                                   \
    "audio/x-raw, format = (string) { S8, U8, S16LE, S16BE, U16LE, U16BE, S24LE, "                 \
    "S24BE, U24LE, U24BE, S32LE, S32BE, U32LE, U32BE }, layout = (string) interleaved, "           \
    "rate = (int) [ 1, 384000 ], channels = (int) [ 1, 8 ]"

#ifndef ADEC_FACTORIES
static GstStaticPadTemplate sink_template =
    GST_STATIC_PAD_TEMPLATE("sink", GST_PAD_SINK, GST_PAD_ALWAYS, GST_STATIC_CAPS(SINK_CAPS));
#endif
static GstStaticPadTemplate src_template =
    GST_STATIC_PAD_TEMPLATE("src", GST_PAD_SRC, GST_PAD_ALWAYS, GST_STATIC_CAPS(SRC_CAPS));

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

typedef struct {
    GstElement parent;
    struct es_dec dec; /* first after the parent: esdec.c */
    GValue values[N_PROPS];
} GstADec;
typedef struct {
    GstElementClass parent_class;
} GstADecClass;

static GType gst_adec_get_type(void);
#ifdef ADEC_FACTORIES
G_DEFINE_ABSTRACT_TYPE(GstADec, gst_adec, GST_TYPE_ELEMENT)
#else
G_DEFINE_TYPE(GstADec, gst_adec, GST_TYPE_ELEMENT)
#endif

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

static void gst_adec_class_init(GstADecClass *klass)
{
    GObjectClass *gobject = G_OBJECT_CLASS(klass);
    GstElementClass *element = GST_ELEMENT_CLASS(klass);
    gobject->set_property = gst_adec_set_property;
    gobject->get_property = gst_adec_get_property;
    gobject->finalize = gst_adec_finalize;
    props_install(gobject, props, N_PROPS);
#if defined(O22N2_MEDIA) && LX_REL >= 22
    g_signal_new("dialog-enhancement-limit-change", G_TYPE_FROM_CLASS(klass), G_SIGNAL_RUN_LAST, 0,
                 NULL, NULL, g_cclosure_marshal_VOID__VOID, G_TYPE_NONE, 0);
#endif
    gst_element_class_add_pad_template(element, gst_static_pad_template_get(&src_template));
#ifndef ADEC_FACTORIES
    gst_element_class_add_pad_template(element, gst_static_pad_template_get(&sink_template));
    gst_element_class_set_static_metadata(
        element, "audio decoder", "Codec/Decoder/Audio",
        "LG's audio decoder for the emulator: passes the stream on to the sink, which sends it "
        "to the host",
        "Beanjar");
#endif
}

#ifdef ADEC_FACTORIES
/* One subclass per stock factory, for its own sink template and metadata */
static void gst_adec_codec_class_init(gpointer klass, gpointer data)
{
    const struct adec_factory *f = data;
    GstElementClass *element = GST_ELEMENT_CLASS(klass);
    gst_element_class_add_pad_template(
        element,
        gst_pad_template_new("sink", GST_PAD_SINK, GST_PAD_ALWAYS, gst_caps_from_string(f->caps)));
    gst_element_class_set_static_metadata(element, f->longname, ADEC_KLASS, f->description,
                                          "Beanjar");
}
#endif

static void gst_adec_init(GstADec *self)
{
    props_init(self->values, props, N_PROPS);
#ifndef ADEC_FACTORIES
    GstElementClass *klass = GST_ELEMENT_GET_CLASS(self);
    es_dec_init((struct es_dec_element *)self, gst_element_class_get_pad_template(klass, "sink"),
                gst_element_class_get_pad_template(klass, "src"), raw_caps);
#endif
}

#ifdef ADEC_FACTORIES
/* The pads from the factory's own class (during the base's init the instance has the base's) */
static void gst_adec_codec_init(GTypeInstance *instance, gpointer klass)
{
    es_dec_init((struct es_dec_element *)instance,
                gst_element_class_get_pad_template(klass, "sink"),
                gst_element_class_get_pad_template(klass, "src"), raw_caps);
}
#endif

static gboolean plugin_init(GstPlugin *plugin)
{
    GST_DEBUG_CATEGORY_INIT(audiodec_debug, "audio_dec", 0, "audio decoder (emulator)");
    /* the stock rank; gstcool.conf raises it to 290 */
#ifdef ADEC_FACTORIES
#if defined(LX_AUDIO_NEW) && !defined(LX_AUDIO_LX)
    const GstRank rank = GST_RANK_PRIMARY;
#else
    const GstRank rank = GST_RANK_SECONDARY;
#endif
    for (unsigned i = 0; i < G_N_ELEMENTS(factories); i++) {
        GTypeQuery q;
        g_type_query(gst_adec_get_type(), &q);
        const GTypeInfo info = {
            .class_size = q.class_size,
            .class_init = gst_adec_codec_class_init,
            .class_data = &factories[i],
            .instance_size = q.instance_size,
            .instance_init = gst_adec_codec_init,
        };
        GType type = g_type_register_static(gst_adec_get_type(), factories[i].type, &info, 0);
        if (!gst_element_register(plugin, factories[i].factory, rank, type))
            return FALSE;
    }
    return TRUE;
#else
    return gst_element_register(plugin, "audio_dec", GST_RANK_PRIMARY, gst_adec_get_type());
#endif
}

#define PACKAGE "beanjar"
#ifdef LX_AUDIO_LX
#define AUDIO_PLUGIN lxaudiodec
#elif defined(LX_AUDIO_NEW)
#define AUDIO_PLUGIN lg_audio_dec_new
#elif defined(O22N2_MEDIA) && LX_REL == 21
#define AUDIO_PLUGIN lxaudiodec
#elif defined(O22N2_MEDIA)
#define AUDIO_PLUGIN lgaudiodec
#else
#define AUDIO_PLUGIN lg_audio_dec
#endif
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, AUDIO_PLUGIN,
                  "LG's audio decoder for the emulator", plugin_init, "1.0", "LGPL", PACKAGE,
                  "Beanjar")
