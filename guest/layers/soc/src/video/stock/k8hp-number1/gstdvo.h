// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 13.30.61.01-HE_DTV_W22H_AFABJAPU's
 * /usr/lib/gstreamer-1.0/libgstdvo.so (plugin dvo), read by its own GStreamer: do not edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw(memory:dvo), format=(string)NV12, width=(int)[ 1, 2147483647 ], height=(int)[ 1, "
     "2147483647 ], framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"rvsink", "GstDvoVideoSink", 0, "Realtek video sink", "Video/Hardware",
     "Realtek SoC videosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"dvovideosink", "GstRvSinkBin", 257, "Realtek video sink", "Sink/Video/Hardware",
     "Realtek SoC videosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"dvofakesink", "GstDvoFakeSink", 128, "Realtek video sink", "Video/Hardware",
     "Realtek SoC videosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
};
