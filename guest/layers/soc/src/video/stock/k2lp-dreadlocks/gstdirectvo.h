// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.70.50.01-HE_DTV_W16P_AFADATAA's
 * /usr/lib/gstreamer-1.0/libgstdirectvo.so (plugin dvo), read by its own GStreamer: do not edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw(memory:directvo), format=(string)NV12, width=(int)[ 1, 2147483647 ], "
     "height=(int)[ 1, 2147483647 ], framerate=(fraction)[ 0/1, 2147483647/1 ]; video/x-raw, "
     "format=(string)BGRA, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ], "
     "framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_template stock_templates_1[] = {
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "video/x-raw, width=(int)[ 32, 4096 ], height=(int)[ 32, 2304 ]"},
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw(memory:directvo), width=(int)[ 32, 4096 ], height=(int)[ 32, 2304 ]; "
     "video/x-raw, width=(int)[ 32, 4096 ], height=(int)[ 32, 2304 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"dvovideosink", "GstDvoVideoSink", 256, "Realtek video sink", "Sink/Video",
     "Realtek SoC videosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"dvofakesink", "GstDvoFakeSink", 128, "Realtek video sink", "Sink/Video",
     "Realtek SoC videosink", "luke.lin <luke.lin@realtek.com>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"dvovideoconvert", "GstDvoVideoConvert", 256, "Realtek video converter",
     "Filter/Converter/Video", "Realtek video converter", "Jason Lin <shangchieh@realtek.com>",
     stock_templates_1, G_N_ELEMENTS(stock_templates_1)},
};
