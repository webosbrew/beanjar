// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.50.70.01-HE_DTV_W18H_AFADATAA's
 * /usr/lib/gstreamer-1.0/libgstaudiodec_new-1.0.so (plugin lg_audio_dec_new), read by its own
 * GStreamer: do not edit. */
static const char stock_caps_0[] =
    "audio/x-raw, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, S24LE, S24BE, U24LE, U24BE, "
    "S32LE, S32BE, U32LE, U32BE }, layout=(string)interleaved, rate=(int)[ 1, 384000 ], "
    "channels=(int)[ 1, 8 ]";
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-ac3; audio/x-eac3; audio/x-private1-ac3"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_2[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-ac4"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_3[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-adpcm"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_4[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/AMR; audio/AMR-WB"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_5[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-dts; audio/x-private1-dts; audio/x-dtsh; audio/x-dtse; audio/x-dtsl"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_6[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-flac"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_7[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg-h"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_8[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-lpcm-1; audio/x-lpcm; audio/x-private-lg-lpcm; audio/x-private2-lpcm; "
     "audio/x-private1-lpcm; audio/x-private-ts-lpcm; audio/x-mulaw; audio/x-alaw"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_9[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-pn-realaudio"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_10[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-vorbis"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_11[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-wma"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_12[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-opus"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_factory stock_factories[] = {
    {"aac_audiodec", "GstAacAudioDec", 256, "AAC audio decoder", "Codec/Decoder/Audio",
     "LG's AAC audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"ac3_audiodec", "GstAc3AudioDec", 256, "AC3 audio decoder", "Codec/Decoder/Audio",
     "LG's AC3 audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
    {"ac4_audiodec", "GstAc4AudioDec", 256, "AC4 audio decoder", "Codec/Decoder/Audio",
     "LG's AC4 audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_2,
     G_N_ELEMENTS(stock_templates_2)},
    {"adpcm_audiodec", "GstAdpcmAudioDec", 256, "ADPCM audio decoder", "Codec/Decoder/Audio",
     "LG's ADPCM audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_3,
     G_N_ELEMENTS(stock_templates_3)},
    {"amr_audiodec", "GstAmrAudioDec", 256, "AMR audio decoder", "Codec/Decoder/Audio",
     "LG's AMR audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_4,
     G_N_ELEMENTS(stock_templates_4)},
    {"dts_audiodec", "GstDtsAudioDec", 256, "DTS audio decoder", "Codec/Decoder/Audio",
     "LG's DTS audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_5,
     G_N_ELEMENTS(stock_templates_5)},
    {"flac_audiodec", "GstFlacAudioDec", 256, "FLAC audio decoder", "Codec/Decoder/Audio",
     "LG's FLAC audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_6,
     G_N_ELEMENTS(stock_templates_6)},
    {"mpegh_audiodec", "GstMpeghAudioDec", 256, "MPEGH audio decoder", "Codec/Decoder/Audio",
     "LG's MPEGH audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_7,
     G_N_ELEMENTS(stock_templates_7)},
    {"pcm_audiodec", "GstPcmAudioDec", 256, "PCM audio decoder", "Codec/Decoder/Audio",
     "LG's PCM audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_8,
     G_N_ELEMENTS(stock_templates_8)},
    {"ra_audiodec", "GstRaAudioDec", 256, "RA audio decoder", "Codec/Decoder/Audio",
     "LG's RA audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_9,
     G_N_ELEMENTS(stock_templates_9)},
    {"vorbis_audiodec", "GstVorbisAudioDec", 256, "VORBIS audio decoder", "Codec/Decoder/Audio",
     "LG's VORBIS audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_10,
     G_N_ELEMENTS(stock_templates_10)},
    {"wma_audiodec", "GstWmaAudioDec", 256, "WMA audio decoder", "Codec/Decoder/Audio",
     "LG's WMA audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_11,
     G_N_ELEMENTS(stock_templates_11)},
    {"opus_audiodec", "GstOpusAudioDec", 256, "OPUS audio decoder", "Codec/Decoder/Audio",
     "LG's OPUS audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_12,
     G_N_ELEMENTS(stock_templates_12)},
};
