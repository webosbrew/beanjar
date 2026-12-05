// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.06.10.01-HE_DTV_WT1H_AFAAABAA's
 * /mnt/lg/res/lglib/gstreamer-1.0/libgstlxvdecbin-1.0.so (plugin vdecsink), read by its own
 * GStreamer: do not edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink_%d", GST_PAD_SINK, GST_PAD_REQUEST,
     "video/x-divx; video/x-h263; video/x-h264; video/x-h265; video/x-hevc; video/x-intel-h263; "
     "video/mpeg, systemstream=(boolean)false; video/x-wmv, wmvversion=(int)3; video/x-msmpeg; "
     "video/x-pn-realvideo, rmversion=(int){ 3, 4 }; video/x-svq, svqversion=(int){ 1, 3 }; "
     "video/x-ffv; video/x-3ivx; video/x-vp8; video/x-xvid; video/x-flash-video; image/jpeg; "
     "video/x-raw; audio/mpeg; audio/x-ac3; audio/x-eac3; audio/x-dts; audio/x-raw; video/x-fd; "
     "audio/x-fd"},
};
static const struct stock_factory stock_factories[] = {
    {"vdecsink", "GstLXVdecBin", 256, "LXVdecBin", "Sink/Image",
     "LG vdec sink bin that process video formats with OpenMax IL Components.",
     "Duhui Lee<duhui.lee@lge.com>", stock_templates_0, G_N_ELEMENTS(stock_templates_0)},
};
