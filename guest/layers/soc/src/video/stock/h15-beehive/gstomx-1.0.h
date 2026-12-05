// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 04.06.30.01-HE_DTV_W15H_AFADABAA's
 * /usr/lib/gstreamer-1.0/libgstomx-1.0.so (plugin omx), read by its own GStreamer: do not edit. */
static const char stock_caps_0[] = "video/x-raw, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 "
                                   "], framerate=(fraction)[ 0/1, 2147483647/1 ]";
static const struct stock_template stock_templates_0[] = {
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-divx; video/x-h263; video/x-h264; video/x-h265, alignment=(string){ au, nal }, "
     "stream-format=(string){ hvc1, hev1, byte-stream }; video/x-hevc; video/x-intel-h263; "
     "video/mpeg, systemstream=(boolean)false; video/x-wmv, wmvversion=(int)3; video/x-msmpeg; "
     "video/x-pn-realvideo, rmversion=(int){ 3, 4 }; video/x-svq, svqversion=(int){ 1, 3 }; "
     "video/x-ffv; video/x-3ivx; video/x-vp8; video/x-vp9; video/x-xvid; video/x-flash-video; "
     "video/x-fd; video/x-raw"},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw, format=(string)I420, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ], "
     "framerate=(fraction)[ 0/1, 2147483647/1 ]"},
};
static const struct stock_template stock_templates_2[] = {
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "image/jpeg, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ], framerate=(fraction)[ 0/1, "
     "2147483647/1 ]"},
};
static const struct stock_template stock_templates_3[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_factory stock_factories[] = {
    {"omx_lxvideodec", "GstOmxLXVIDEODec", 256, "OpenMAX IL LG Lx video decoder",
     "Codec/Decoder/Video", "LGE Decodes video with OpenMAX IL", "duhui.lee@lge.com",
     stock_templates_0, G_N_ELEMENTS(stock_templates_0)},
    {"omx_lxvideosink", "GstOmxLXVideoSink", 256, "OpenMAX IL videosink element", "Video/Sink",
     "Renders video", "Felipe Contreras", stock_templates_1, G_N_ELEMENTS(stock_templates_1)},
    {"omx_lxmjpegdec", "GstOmxLXMJPEGDec", 256, "OpenMAX IL LG Lx mjpeg decoder",
     "MJPEG Decoder/Video", "LGE MJPEGDecodes video with OpenMAX IL", "duhui.lee@lge.com",
     stock_templates_2, G_N_ELEMENTS(stock_templates_2)},
    {"omx_lxdumpsink", "GstOmxLXDUMPSink", 0, "OpenMAX IL dumpsink element", "Dump/Sink",
     "file dump", "Felipe Contreras", stock_templates_3, G_N_ELEMENTS(stock_templates_3)},
};
