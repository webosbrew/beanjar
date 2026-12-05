// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 43.22.73.01-HE_DTV_W22H_AFABATPU's
 * /usr/lib/gstreamer-1.0/libgstrtkalsa.so (plugin rtkalsa), read by its own GStreamer: do not edit.
 */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, rate=(int)48000, "
     "channels=(int){ 2, 6, 8 }; audio/x-ac3, framed=(boolean)true; audio/x-eac3, "
     "framed=(boolean)true; audio/x-dts, framed=(boolean)true, block-size=(int){ 512, 1024, 2048 "
     "}; audio/mpeg, mpegversion=(int)1, mpegaudioversion=(int)[ 1, 2 ], parsed=(boolean)true"},
};
static const struct stock_factory stock_factories[] = {
    {"rasink", "GstRtkAlsaSink", 0, "Realtek ALSA sink", "Audio/Hardware", "Realtek SoC audiosink",
     "luke.lin <luke.lin@realtek.com>", stock_templates_0, G_N_ELEMENTS(stock_templates_0)},
    {"rtkalsasink", "GstRaSinkBin", 257, "Realtek ALSA sink", "Sink/Audio/Hardware",
     "Realtek SoC audiosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
};
