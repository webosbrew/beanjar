// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 43.11.77.01-HE_DTV_W26O_AFABATAA's
 * /usr/lib/gstreamer-1.0/libgstlgaudiosink.so (plugin lgaudiosink), read by its own GStreamer: do
 * not edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-raw, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, S24LE, S24BE, U24LE, "
     "U24BE, S32LE, S32BE, U32LE, U32BE }, layout=(string)interleaved, rate=(int)[ 1, 384000 ], "
     "channels=(int)[ 1, 10 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"audiosink", "GstLgAudioRender", 128, "audio sink", "Sink/Audio", "LG's audio sink element",
     "Jaeyoun Jung <jaey.jung@lge.com>", stock_templates_0, G_N_ELEMENTS(stock_templates_0)},
};
