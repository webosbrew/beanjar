// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 04.44.16.01-HE_DTV_N21D_AFAAATAA's
 * /usr/lib/gstreamer-1.0/libgstomx.so (plugin omx), read by its own GStreamer: do not edit. */
static const char stock_caps_0[] =
    "video/x-raw, vendor=(string)mstar, width=(int)[ 0, 2147483647 ], height=(int)[ 0, 2147483647 "
    "], framerate=(fraction)[ 0/1, 2147483647/1 ]";
static const char stock_caps_1[] = "EMPTY";
static const char stock_caps_2[] = "audio/x-raw, rate=(int)[ 8000, 96000 ], format=(string)S16LE, "
                                   "layout=(string)interleaved, channels=(int)[ 1, 12 ]";
static const char stock_caps_3[] = "audio/x-raw(mode:passthrough), rate=(int)[ 8000, 48000 ], "
                                   "format=(string)U8, channels=(int)[ 1, 12 ]";
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/mpeg, mpegversion=(int)[ 1, 2 ], systemstream=(boolean)false, parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/mpeg, mpegversion=(int)4, systemstream=(boolean)false, parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_2[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-raw, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, S24_32LE, S24_32BE, "
     "U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, U24BE, S20LE, S20BE, "
     "U20LE, U20BE, S18LE, S18BE, U18LE, U18BE }, layout=(string)interleaved, rate=(int)[ 8000, "
     "384000 ], channels=(int)[ 0, 12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_3[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-raw; audio/x-raw(mode:passthrough), format=(string){ S8, U8, S16LE, S16BE, U16LE, "
     "U16BE, S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, "
     "U24LE, U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, "
     "F64BE }, layout=(string)interleaved, rate=(int)[ 1, 2147483647 ], channels=(int)[ 0, "
     "2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_4[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)1, layer=(int)2, mpegaudioversion=(int)[ 1, 3 ], rate=(int)[ "
     "8000, 96000 ], channels=(int)[ 1, 2 ], parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 8000, 48000 ], format=(string)U8, "
     "layout=(string)interleaved, channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_5[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)1, layer=(int)3, mpegaudioversion=(int)[ 1, 3 ], rate=(int)[ "
     "8000, 48000 ], channels=(int)[ 1, 2 ], parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 8000, 48000 ], layout=(string)interleaved, "
     "format=(string)U8, channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_6[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-ac3; audio/x-eac3; audio/ac3; audio/x-private1-ac3, framed=(boolean)true, "
     "rate=(int)[ 32000, 48000 ], channels=(int)[ 1, 12 ], alignment=(string)frame"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 1, 2147483647 ], format=(string)U8, "
     "layout=(string)interleaved, channels=(int)[ 1, 2147483647 ]"},
};
static const struct stock_template stock_templates_7[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-wma, wmaversion=(int)[ 2, 4 ], rate=(int)[ 8000, 96000 ], channels=(int)[ 1, 6 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_2},
};
static const struct stock_template stock_templates_8[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)[ 2, 4 ], rate=(int)[ 8000, 96000 ], channels=(int)[ 0, 8 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 8000, 96000 ], format=(string)U8, "
     "layout=(string)interleaved, channels=(int)[ 0, 2147483647 ]"},
};
static const struct stock_template stock_templates_9[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-vorbis, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 2 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_3},
};
static const struct stock_template stock_templates_10[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-adpcm; audio/x-mulaw; audio/x-alaw, rate=(int)[ 1, 96000 ], channels=(int)[ 1, 10 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_2},
};
static const struct stock_template stock_templates_11[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-private-ts-lpcm; audio/x-lpcm-1; audio/x-private-lg-lpcm; audio/x-private1-lpcm; "
     "audio/x-private2-lpcm"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 96000 ], format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, U24BE, F32LE, F32BE }, "
     "layout=(string)interleaved, channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_12[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/AMR; audio/AMR-WB, rate=(int)[ 8000, 16000 ], channels=(int)[ 1, 2 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 48000 ], format=(string)S16LE, channels=(int)[ 1, 12 ], "
     "layout=(string)interleaved"},
};
static const struct stock_template stock_templates_13[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-flac, rate=(int)[ 8000, 96000 ], channels=(int)[ 1, 6 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_2},
};
static const struct stock_template stock_templates_14[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg-h"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 7350, 96000 ], format=(string)U8, "
     "layout=(string)interleaved, channels=(int)[ 1, 16 ]"},
};
static const struct stock_template stock_templates_15[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-ac4, rate=(int)[ 41000, 48000 ], channels=(int)[ 1, 12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw(mode:passthrough), rate=(int)[ 41000, 48000 ], format=(string)U8, "
     "layout=(string)interleaved, channels=(int)[ 1, 2147483647 ]"},
};
static const struct stock_template stock_templates_16[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h263, variant=(string)itu, parsed=(boolean)true, width=(int)[ 1, 2147483647 ], "
     "height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_17[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h264, parsed=(boolean)true, stream-format=(string){ avc, avc3, byte-stream }, "
     "alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_18[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h264, parsed=(boolean)true, stream-format=(string){ avc, avc3, byte-stream }, "
     "format=(string)mvc1, alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_19[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "image/jpeg, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "video/x-raw(memory:DMABuf), format=(string)YUY2, width=(int)[ 1, 2147483647 ], height=(int)[ "
     "1, 2147483647 ], framerate=(fraction)[ 0/1, 2147483647/1 ]; video/x-raw, format=(string){ "
     "NV16_10LE32, NV12_10LE32, NV16, YUY2, YVYU, UYVY, NV12, I420, RGB16, BGR16, ABGR, ARGB, "
     "GRAY8 }, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ], framerate=(fraction)[ "
     "0/1, 2147483647/1 ]"},
};
static const struct stock_template stock_templates_20[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-wmv, wmvversion=(int)3"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_21[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/vc1; video/x-wmv, wmvversion=(int)3, format=(string)WVC1"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_22[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-divx, divxversion=(int)3, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 "
     "]; video/x-3ivx, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]; "
     "video/x-msmpeg, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_23[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-divx, divxversion=(int)[ 4, 5 ], width=(int)[ 1, 2147483647 ], height=(int)[ 1, "
     "2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_24[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-cavs"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_25[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-vp8, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_26[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-vp9"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_27[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h265, parsed=(boolean)true, stream-format=(string){ hvc1, hev1, byte-stream }, "
     "alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_28[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-flash-video"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_29[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-opus, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_3},
};
static const struct stock_template stock_templates_30[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-av1"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_31[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-raw(memory:DMABuf), format=(string){ YUY2 }, width=(int)[ 1, 2147483647 ], "
     "height=(int)[ 1, 2147483647 ], framerate=(fraction)[ 0/1, 2147483647/1 ]; video/x-raw, "
     "format=(string){ YUY2 }, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ], "
     "framerate=(fraction)[ 0/1, 2147483647/1 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "video/x-h264, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"omxmpeg2videodec", "GstOMXMPEG2VideoDec-omxmpeg2videodec", 256,
     "mtk video omx MPEG2 Video Decoder", "Codec/Decoder/Hardware", "mtk decodersink",
     "gain.luo <gavin.luo@mediatek.com>", stock_templates_0, G_N_ELEMENTS(stock_templates_0)},
    {"omxmpeg4videodec", "GstOMXMPEG4VideoDec-omxmpeg4videodec", 256,
     "mtk video omx MPEG4 Video Decoder", "Codec/Decoder/Hardware", "mtk decodersink",
     "gain.luo <gavin.luo@mediatek.com>", stock_templates_1, G_N_ELEMENTS(stock_templates_1)},
    {"omxaudiosink", "GstOMXAnalogAudioSink-omxaudiosink", 256, "OpenMAX Analog Audio Sink",
     "Sink/Audio/Hardware", "Output analog audio", "howard-jh.huang <Howard-JH.Huang@mediatek.com>",
     stock_templates_2, G_N_ELEMENTS(stock_templates_2)},
    {"omxaudiopassthroughsink", "GstOMXAudioPassthroughSink-omxaudiopassthroughsink", 128,
     "OpenMAX Passthrough Audio Sink", "Sink/Audio/Hardware", "Output audio through HDMI",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_3,
     G_N_ELEMENTS(stock_templates_3)},
    {"omxmp2dec", "GstOMXMP2Dec-omxmp2dec", 256, "OpenMAX MP2 Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode MP2 audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_4,
     G_N_ELEMENTS(stock_templates_4)},
    {"omxmp3dec", "GstOMXMP3Dec-omxmp3dec", 256, "OpenMAX MP3 Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode MP3 audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_5,
     G_N_ELEMENTS(stock_templates_5)},
    {"omxac3dec", "GstOMXAC3Dec-omxac3dec", 256, "OpenMAX AC3 Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode AC3 audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_6,
     G_N_ELEMENTS(stock_templates_6)},
    {"omxwmadec", "GstOMXWMADec-omxwmadec", 256, "OpenMAX WMA Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode WMA audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_7,
     G_N_ELEMENTS(stock_templates_7)},
    {"omxaacdec", "GstOMXAACDec-omxaacdec", 256, "OpenMAX AAC Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode AAC audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_8,
     G_N_ELEMENTS(stock_templates_8)},
    {"omxvorbisdec", "GstOMXVORBISDec-omxvorbisdec", 256, "OpenMAX VORBIS Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode VORBIS audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_9,
     G_N_ELEMENTS(stock_templates_9)},
    {"omxadpcmdec", "GstOMXADPCMDec-omxadpcmdec", 256, "OpenMAX ADPCM Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode ADPCM audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_10,
     G_N_ELEMENTS(stock_templates_10)},
    {"omxlpcmdec", "GstOMXLPCMDec-omxlpcmdec", 256, "OpenMAX LPCM Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode LPCM audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_11,
     G_N_ELEMENTS(stock_templates_11)},
    {"omxamrdec", "GstOMXAMRDec-omxamrdec", 256, "OpenMAX AMR Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode AMR audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_12,
     G_N_ELEMENTS(stock_templates_12)},
    {"omxflacdec", "GstOMXFLACDec-omxflacdec", 256, "OpenMAX FLAC Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode FLAC audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_13,
     G_N_ELEMENTS(stock_templates_13)},
    {"omxmpeghdec", "GstOMXMPEGHDec-omxmpeghdec", 256, "OpenMAX MPEGH Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode MPEGH audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_14,
     G_N_ELEMENTS(stock_templates_14)},
    {"omxac4dec", "GstOMXAC4Dec-omxac4dec", 256, "OpenMAX AC4 Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode AC4 audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_15,
     G_N_ELEMENTS(stock_templates_15)},
    {"omxh263dec", "GstOMXH263Dec-omxh263dec", 256, "mtk video omx H.263 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_16, G_N_ELEMENTS(stock_templates_16)},
    {"omxh264dec", "GstOMXH264Dec-omxh264dec", 256, "mtk video omx H.264 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_17, G_N_ELEMENTS(stock_templates_17)},
    {"omxmvcdec", "GstOMXMVCDec-omxmvcdec", 257, "mtk video omx MVC Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_18, G_N_ELEMENTS(stock_templates_18)},
    {"omxmjpegdec", "GstOMXMJPEGDec-omxmjpegdec", 256, "OpenMAX MJPEG Video Decoder",
     "Codec/Decoder/Video/Hardware", "Decode MJPEG video streams",
     "Gavin.Luo<gavin.luoe@mediatek.com>", stock_templates_19, G_N_ELEMENTS(stock_templates_19)},
    {"omxwmvdec", "GstOMXWMVDec-omxwmvdec", 256, "OpenMAX WMV Video Decoder", "Codec/Decoder/Video",
     "Decode WMV video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_20, G_N_ELEMENTS(stock_templates_20)},
    {"omxvc1dec", "GstOMXVC1Dec-omxvc1dec", 256, "mtk video omx VC1 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_21, G_N_ELEMENTS(stock_templates_21)},
    {"omxdivx3dec", "GstOMXDIVX3Dec-omxdivx3dec", 256, "OpenMAX DIVX 3 Video Decoder",
     "Codec/Decoder/Video", "Decode DIVX 3 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_22,
     G_N_ELEMENTS(stock_templates_22)},
    {"omxdivx4dec", "GstOMXDIVX4Dec-omxdivx4dec", 256, "OpenMAX DIVX 4 Video Decoder",
     "Codec/Decoder/Video", "Decode DIVX 4 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_23,
     G_N_ELEMENTS(stock_templates_23)},
    {"omxavsdec", "GstOMXAVSDec-omxavsdec", 256, "mtk video omx AVS Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_24, G_N_ELEMENTS(stock_templates_24)},
    {"omxvp8dec", "GstOMXVP8Dec-omxvp8dec", 256, "mtk video omx VP8 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_25, G_N_ELEMENTS(stock_templates_25)},
    {"omxvp9dec", "GstOMXVP9Dec-omxvp9dec", 256, "mtk video omx VP9 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_26, G_N_ELEMENTS(stock_templates_26)},
    {"omxhevcdec", "GstOMXHEVCDec-omxhevcdec", 256, "mtk video omx HEVC Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_27, G_N_ELEMENTS(stock_templates_27)},
    {"omxflvcdec", "GstOMXFLVDec-omxflvcdec", 256, "mtk video omx FLV Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_28, G_N_ELEMENTS(stock_templates_28)},
    {"omxopusdec", "GstOMXOPUSDec-omxopusdec", 256, "OpenMAX OPUS Audio Decoder",
     "Codec/Decoder/Audio/Hardware", "Decode OPUS audio streams",
     "howard-jh.huang <Howard-JH.Huang@mediatek.com>", stock_templates_29,
     G_N_ELEMENTS(stock_templates_29)},
    {"omxav1dec", "GstOMXAV1Dec-omxav1dec", 256, "mtk video omx AV1 Video Decoder",
     "Codec/Decoder/Hardware", "mtk decodersink", "gain.luo <gavin.luo@mediatek.com>",
     stock_templates_30, G_N_ELEMENTS(stock_templates_30)},
    {"omxh264enc", "GstOMXH264Enc-omxh264enc", 256, "OpenMAX H.264 Video Encoder",
     "Codec/Encoder/Video", "Encode H.264 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_31,
     G_N_ELEMENTS(stock_templates_31)},
};
