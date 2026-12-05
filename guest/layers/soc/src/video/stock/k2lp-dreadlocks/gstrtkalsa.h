// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.70.50.01-HE_DTV_W16P_AFADATAA's
 * /usr/lib/gstreamer-1.0/libgstrtkalsa.so (plugin rtkalsa), read by its own GStreamer: do not edit.
 */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-raw, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, S24_32LE, S24_32BE, "
     "U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, U24BE, S20LE, S20BE, "
     "U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }, "
     "layout=(string)interleaved, rate=(int)[ 1, 2147483647 ], channels=(int)[ 1, 2147483647 ]; "
     "audio/x-ac3, framed=(boolean)true; audio/x-eac3, framed=(boolean)true; audio/x-dts, "
     "framed=(boolean)true, block-size=(int){ 512, 1024, 2048 }; audio/mpeg, mpegversion=(int)1, "
     "mpegaudioversion=(int)[ 1, 2 ], parsed=(boolean)true"},
};
static const struct stock_factory stock_factories[] = {
    {"rtkalsasink", "GstRtkAlsaSink", 256, "Realtek ALSA sink", "Sink/Audio",
     "Realtek SoC audiosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
};
