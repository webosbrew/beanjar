// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.50.70.01-HE_DTV_W18H_AFADATAA's
 * /usr/lib/gstreamer-1.0/libgstaudiodec-1.0.so (plugin lg_audio_dec), read by its own GStreamer: do
 * not edit. */
static const char stock_caps_0[] =
    "audio/x-raw, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, S24LE, S24BE, U24LE, U24BE, "
    "S32LE, S32BE, U32LE, U32BE }, layout=(string)interleaved, rate=(int)[ 1, 384000 ], "
    "channels=(int)[ 1, 8 ]";
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg; audio/mpeg-h; audio/x-dts; audio/x-private1-dts; audio/x-dtsh; audio/x-dtse; "
     "audio/x-dtsl; audio/x-ac3; audio/x-eac3; audio/x-private1-ac3; audio/x-wma; "
     "audio/x-pn-realaudio; audio/x-lpcm-1; audio/x-lpcm; audio/x-private-lg-lpcm; "
     "audio/x-private2-lpcm; audio/x-private1-lpcm; audio/x-private-ts-lpcm; audio/x-adpcm; "
     "audio/x-vorbis; audio/AMR; audio/AMR-WB; audio/x-opus; audio/x-flac; audio/x-mulaw; "
     "audio/x-alaw; audio/x-fd"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-ac4"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_factory stock_factories[] = {
    {"audio_dec", "GstADec", 0, "audio decoder", "Codec/Decoder/Audio",
     "LG's audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"ac4_dec", "GstAc4Dec", 0, "AC4 audio decoder", "Codec/Decoder/Audio",
     "LG's AC4 audio decoder element", "Minho Hwang <minho.hwang@lge.com>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
};
