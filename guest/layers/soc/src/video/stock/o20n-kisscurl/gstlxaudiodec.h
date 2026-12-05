// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 03.70.05.01-HE_DTV_W21O_AFABATAA's
 * /usr/lib/gstreamer-1.0/libgstlxaudiodec.so (plugin lxaudiodec), read by its own GStreamer: do not
 * edit. */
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
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-flac"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_6[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg-h"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_7[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-lpcm-1; audio/x-lpcm; audio/x-private-lg-lpcm; audio/x-private2-lpcm; "
     "audio/x-private1-lpcm; audio/x-private-ts-lpcm; audio/x-mulaw; audio/x-alaw"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_8[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-vorbis"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_9[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-wma"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_10[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-opus"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_11[] = {
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-alac"},
};
static const struct stock_factory stock_factories[] = {
    {"aac_audiodec", "GstLxAudioDecAac", 128, "AAC audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's AAC audio decoder element", "Jihoon Lee <gaius.lee@lge.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"ac3_audiodec", "GstLxAudioDecAc3", 128, "AC3 audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's AC3 audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
    {"ac4_audiodec", "GstLxAudioDecAc4", 128, "AC4 audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's AC4 audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_2,
     G_N_ELEMENTS(stock_templates_2)},
    {"adpcm_audiodec", "GstLxAudioDecAdpcm", 128, "ADPCM audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's ADPCM audio decoder element",
     "Minho Hwang <minho.hwang@lge.com>", stock_templates_3, G_N_ELEMENTS(stock_templates_3)},
    {"amr_audiodec", "GstLxAudioDecAmr", 128, "AMR audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's AMR audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_4,
     G_N_ELEMENTS(stock_templates_4)},
    {"flac_audiodec", "GstLxFlacAudioDecFlac", 128, "FLAC audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's FLAC audio decoder element",
     "Minho Hwang <minho.hwang@lge.com>", stock_templates_5, G_N_ELEMENTS(stock_templates_5)},
    {"mpegh_audiodec", "GstLxAudioDecMpegh", 128, "MPEGH audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's MPEGH audio decoder element",
     "Minho Hwang <minho.hwang@lge.com>", stock_templates_6, G_N_ELEMENTS(stock_templates_6)},
    {"pcm_audiodec", "GstLxAudioDecPcm", 128, "PCM audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's PCM audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_7,
     G_N_ELEMENTS(stock_templates_7)},
    {"vorbis_audiodec", "GstLxAudioDecVorbis", 128, "VORBIS audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's VORBIS audio decoder element",
     "Minho Hwang <minho.hwang@lge.com>", stock_templates_8, G_N_ELEMENTS(stock_templates_8)},
    {"wma_audiodec", "GstLxAudioDecWma", 128, "WMA audio decoder", "Codec/Decoder/Audio/Hardware",
     "LG's WMA audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_9,
     G_N_ELEMENTS(stock_templates_9)},
    {"opus_audiodec", "GstLxAudioDecOpus", 128, "OPUS audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's OPUS audio decoder element",
     "Minho Hwang <minho.hwang@lge.com>", stock_templates_10, G_N_ELEMENTS(stock_templates_10)},
    {"alac_audiodec", "GstLxAudioDecALAC", 128, "ALAC audio decoder",
     "Codec/Decoder/Audio/Hardware", "LG's ALAC audio decoder element",
     "Jeong-il Son <jeongil.son@lge.com>", stock_templates_11, G_N_ELEMENTS(stock_templates_11)},
};
