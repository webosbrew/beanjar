// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 23.25.55.01-HE_DTV_W22O_AFABATPU's
 * /usr/lib/gstreamer-1.0/libgstlxvideodec.so (plugin lxvideodec), read by its own GStreamer: do not
 * edit. */
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h263; video/x-h264; video/x-h265, alignment=(string){ au, nal }, "
     "stream-format=(string){ hvc1, hev1, byte-stream }; video/x-hevc; video/x-intel-h263; "
     "video/mpeg, systemstream=(boolean)false; video/x-wmv, wmvversion=(int)3; video/x-svq, "
     "svqversion=(int){ 1, 3 }; video/x-ffv; video/x-3ivx; video/x-vp8; video/x-vp9; video/x-xvid; "
     "video/x-flash-video; video/x-fd; video/x-raw; video/x-cavs; video/x-avs2; video/x-av1; "
     "video/x-h266, stream-format=(string){ vvc1, vvi1, byte-stream }, alignment=(string){ au }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "video/x-raw, format=(string)I420, framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h263; video/x-h264; video/x-h265, alignment=(string){ au, nal }, "
     "stream-format=(string){ hvc1, hev1, byte-stream }; video/x-hevc; video/x-intel-h263; "
     "video/mpeg, systemstream=(boolean)false; video/x-wmv, wmvversion=(int)3; "
     "video/x-pn-realvideo, rmversion=(int){ 3, 4 }; video/x-svq, svqversion=(int){ 1, 3 }; "
     "video/x-ffv; video/x-3ivx; video/x-vp8; video/x-vp9; video/x-xvid; video/x-flash-video; "
     "video/x-fd; video/x-raw; video/x-cavs; video/x-avs2; video/x-av1; video/x-h266, "
     "stream-format=(string){ vvc1, vvi1, byte-stream }, alignment=(string){ au }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "video/x-raw, format=(string)I420, width=(int)[ 16, 8192 ], height=(int)[ 16, 8192 ], "
     "framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"omx_lxvideodec", "GstLXVideoDec", 128, "LG LX Video Decoder", "Codec/Decoder/Video/Hardware",
     "Decode all supported video codecs", "Jung Jaeyoun (jaey.jung@lge.com)", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"lxvideodec", "GstLXVideoDec", 256, "LG LX Video Decoder", "Codec/Decoder/Video/Hardware",
     "Decode all supported video codecs", "Jung Jaeyoun (jaey.jung@lge.com)", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"dvbin", "GstDVBin", 291, "Dolby-Vision splitter, metaparser, decoder", "Codec/Decoder/Video",
     "LGE SIC video decoder bin class.", "Hyunwoo Park <hyonwoo.park@lge.com>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
};
