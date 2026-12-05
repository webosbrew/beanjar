// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.50.70.01-HE_DTV_W18H_AFADATAA's
 * /usr/lib/gstreamer-1.0/libgstlxvideosink-1.0.so (plugin lxvideosink), read by its own GStreamer:
 * do not edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw, format=(string)I420, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ], "
     "framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"omx_lxvideosink", "GstLxVideoSink", 128, "LG BSP Video Sink", "Video/Sink",
     "LG BSP Video Sink Element", "Jaeseop So <jaeseop.so@lge.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"lxvideosink", "GstLxVideoSink", 256, "LG BSP Video Sink", "Video/Sink",
     "LG BSP Video Sink Element", "Jaeseop So <jaeseop.so@lge.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
};
