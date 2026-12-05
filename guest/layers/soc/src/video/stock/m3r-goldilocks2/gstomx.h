// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.40.97.01-HE_DTV_W19R_AFAAATAA's
 * /usr/lib/gstreamer-1.0/libgstomx.so (plugin omx), read by its own GStreamer: do not edit. */
static const char stock_caps_0[] =
    "video/x-raw, vendor=(string)mstar, width=(int)[ 0, 2147483647 ], height=(int)[ 0, 2147483647 "
    "], framerate=(fraction)[ 0/1, 2147483647/1 ]";
static const char stock_caps_1[] = "audio/x-raw, rate=(int)[ 8000, 96000 ], format=(string)S16LE, "
                                   "layout=(string)interleaved, channels=(int)[ 1, 12 ]";
static const char stock_caps_2[] = "audio/x-raw, rate=(int)[ 8000, 48000 ], format=(string)S16LE, "
                                   "layout=(string)interleaved, channels=(int)[ 1, 12 ]";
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
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, "EMPTY"},
};
static const struct stock_template stock_templates_3[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)1, layer=(int)2, mpegaudioversion=(int)[ 1, 3 ], rate=(int)[ "
     "8000, 96000 ], channels=(int)[ 1, 2 ], parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 48000 ], format=(string)S16LE, layout=(string)interleaved, "
     "channels=(int)[ 1, 10 ]"},
};
static const struct stock_template stock_templates_4[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)1, layer=(int)3, mpegaudioversion=(int)[ 1, 3 ], rate=(int)[ "
     "8000, 48000 ], channels=(int)[ 1, 2 ], parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 48000 ], layout=(string)interleaved, format=(string)S16LE, "
     "channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_5[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-ac3; audio/x-eac3; audio/ac3; audio/x-private1-ac3, framed=(boolean)true, "
     "rate=(int)[ 32000, 48000 ], channels=(int)[ 1, 12 ], alignment=(string)frame"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 32000, 48000 ], format=(string)S16LE, layout=(string)interleaved, "
     "channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_6[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-wma, wmaversion=(int)[ 2, 4 ], rate=(int)[ 8000, 96000 ], channels=(int)[ 1, 6 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_7[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)[ 2, 4 ], rate=(int)[ 8000, 96000 ], channels=(int)[ 0, 8 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 96000 ], format=(string)S16LE, layout=(string)interleaved, "
     "channels=(int)[ 0, 12 ]"},
};
static const struct stock_template stock_templates_8[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-vorbis, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 2 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_2},
};
static const struct stock_template stock_templates_9[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-pn-realaudio, raversion=(int)8, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 2 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_2},
};
static const struct stock_template stock_templates_10[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-dts; audio/x-dtsh; audio/x-dtsl; audio/x-dtse"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 192000 ], layout=(string)interleaved, format=(string)S16LE, "
     "channels=(int)[ 0, 12 ]"},
};
static const struct stock_template stock_templates_11[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-adpcm; audio/x-mulaw; audio/x-alaw, rate=(int)[ 1, 96000 ], channels=(int)[ 1, 10 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_12[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-private-ts-lpcm; audio/x-lpcm-1; audio/x-private-lg-lpcm; audio/x-private1-lpcm; "
     "audio/x-private2-lpcm"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 96000 ], format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, U24BE, F32LE, F32BE }, "
     "layout=(string)interleaved, channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_13[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/AMR; audio/AMR-WB, rate=(int)[ 8000, 16000 ], channels=(int)[ 1, 2 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 48000 ], format=(string)S16LE, channels=(int)[ 1, 12 ], "
     "layout=(string)interleaved"},
};
static const struct stock_template stock_templates_14[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-flac, rate=(int)[ 8000, 96000 ], channels=(int)[ 1, 6 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_15[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg-h, rate=(int)[ 7350, 96000 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 7350, 96000 ], format=(string)S16LE, layout=(string)interleaved, "
     "channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_16[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-ac4, rate=(int)[ 41000, 48000 ], channels=(int)[ 1, 12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 41000, 48000 ], format=(string)S16LE, layout=(string)interleaved, "
     "channels=(int)[ 1, 12 ]"},
};
static const struct stock_template stock_templates_17[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h263, variant=(string)itu, parsed=(boolean)true, width=(int)[ 1, 2147483647 ], "
     "height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_18[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h264, parsed=(boolean)true, stream-format=(string){ avc, avc3, byte-stream }, "
     "alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_19[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h264, parsed=(boolean)true, stream-format=(string){ avc, avc3, byte-stream }, "
     "format=(string)mvc1, alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_20[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "image/jpeg, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_21[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-wmv, wmvversion=(int)3"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_22[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/vc1; video/x-wmv, wmvversion=(int)3, format=(string)WVC1"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_23[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-divx, divxversion=(int)3, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 "
     "]; video/x-3ivx, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]; "
     "video/x-msmpeg, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_24[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-divx, divxversion=(int)[ 4, 5 ], width=(int)[ 1, 2147483647 ], height=(int)[ 1, "
     "2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_25[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-pn-realvideo, width=(int)[ 1, 2147483647 ], height=(int)[ 1, 2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_26[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-cavs"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_27[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-vp8, width=(int)[ 16, 4096 ], height=(int)[ 16, 4096 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_28[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-vp9"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_29[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h265, parsed=(boolean)true, stream-format=(string){ hvc1, hev1, byte-stream }, "
     "alignment=(string){ au, nal }"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_30[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-flash-video"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_31[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-opus, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS,
     "audio/x-raw, rate=(int)[ 8000, 48000 ], format=(string)S16LE, channels=(int)[ 1, 12 ]"},
};
static const struct stock_factory stock_factories[] = {
    {"omxmpeg2videodec", "GstOMXMPEG2VideoDec-omxmpeg2videodec", 256, "OpenMAX MPEG2 Video Decoder",
     "Codec/Decoder/Video", "Decode MPEG2 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"omxmpeg4videodec", "GstOMXMPEG4VideoDec-omxmpeg4videodec", 256, "OpenMAX MPEG4 Video Decoder",
     "Codec/Decoder/Video", "Decode MPEG4 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
    {"omxaudiosink", "GstOMXAnalogAudioSink-omxaudiosink", 256, "OpenMAX Analog Audio Sink",
     "Sink/Audio", "Output analog audio", "Josep Torra <josep@fluendo.com>", stock_templates_2,
     G_N_ELEMENTS(stock_templates_2)},
    {"omxmp2dec", "GstOMXMP2Dec-omxmp2dec", 256, "OpenMAX MP2 Audio Decoder", "Codec/Decoder/Audio",
     "Decode MP2 audio streams", "MStar Semiconductor Inc", stock_templates_3,
     G_N_ELEMENTS(stock_templates_3)},
    {"omxmp3dec", "GstOMXMP3Dec-omxmp3dec", 256, "OpenMAX MP3 Audio Decoder", "Codec/Decoder/Audio",
     "Decode MP3 audio streams", "MStar Semiconductor Inc", stock_templates_4,
     G_N_ELEMENTS(stock_templates_4)},
    {"omxac3dec", "GstOMXAC3Dec-omxac3dec", 256, "OpenMAX AC3 Audio Decoder", "Codec/Decoder/Audio",
     "Decode AC3 audio streams", "MStar Semiconductor Inc", stock_templates_5,
     G_N_ELEMENTS(stock_templates_5)},
    {"omxwmadec", "GstOMXWMADec-omxwmadec", 256, "OpenMAX WMA Audio Decoder", "Codec/Decoder/Audio",
     "Decode WMA audio streams", "MStar Semiconductor Inc", stock_templates_6,
     G_N_ELEMENTS(stock_templates_6)},
    {"omxaacdec", "GstOMXAACDec-omxaacdec", 256, "OpenMAX AAC Audio Decoder", "Codec/Decoder/Audio",
     "Decode AAC audio streams", "MStar Semiconductor Inc", stock_templates_7,
     G_N_ELEMENTS(stock_templates_7)},
    {"omxvorbisdec", "GstOMXVORBISDec-omxvorbisdec", 256, "OpenMAX VORBIS Audio Decoder",
     "Codec/Decoder/Audio", "Decode VORBIS audio streams", "MStar Semiconductor Inc",
     stock_templates_8, G_N_ELEMENTS(stock_templates_8)},
    {"omxradec", "GstOMXRADec-omxradec", 256, "OpenMAX RA Audio Decoder", "Codec/Decoder/Audio",
     "Decode RA audio streams", "MStar Semiconductor Inc", stock_templates_9,
     G_N_ELEMENTS(stock_templates_9)},
    {"omxdtsdec", "GstOMXDTSDec-omxdtsdec", 256, "OpenMAX DTS Audio Decoder", "Codec/Decoder/Audio",
     "Decode DTS audio streams", "MStar Semiconductor Inc", stock_templates_10,
     G_N_ELEMENTS(stock_templates_10)},
    {"omxadpcmdec", "GstOMXADPCMDec-omxadpcmdec", 256, "OpenMAX ADPCM Audio Decoder",
     "Codec/Decoder/Audio", "Decode ADPCM audio streams", "MStar Semiconductor Inc",
     stock_templates_11, G_N_ELEMENTS(stock_templates_11)},
    {"omxlpcmdec", "GstOMXLPCMDec-omxlpcmdec", 256, "OpenMAX LPCM Audio Decoder",
     "Codec/Decoder/Audio", "Decode LPCM audio streams", "MStar Semiconductor Inc",
     stock_templates_12, G_N_ELEMENTS(stock_templates_12)},
    {"omxamrdec", "GstOMXAMRDec-omxamrdec", 256, "OpenMAX AMR Audio Decoder", "Codec/Decoder/Audio",
     "Decode AMR audio streams", "MStar Semiconductor Inc", stock_templates_13,
     G_N_ELEMENTS(stock_templates_13)},
    {"omxflacdec", "GstOMXFLACDec-omxflacdec", 256, "OpenMAX FLAC Audio Decoder",
     "Codec/Decoder/Audio", "Decode FLAC audio streams", "MStar Semiconductor Inc",
     stock_templates_14, G_N_ELEMENTS(stock_templates_14)},
    {"omxmpeghdec", "GstOMXMPEGHDec-omxmpeghdec", 256, "OpenMAX MPEGH Audio Decoder",
     "Codec/Decoder/Audio", "Decode MPEGH audio streams", "MStar Semiconductor Inc",
     stock_templates_15, G_N_ELEMENTS(stock_templates_15)},
    {"omxac4dec", "GstOMXAC4Dec-omxac4dec", 256, "OpenMAX AC4 Audio Decoder", "Codec/Decoder/Audio",
     "Decode AC4 audio streams", "MStar Semiconductor Inc", stock_templates_16,
     G_N_ELEMENTS(stock_templates_16)},
    {"omxh263dec", "GstOMXH263Dec-omxh263dec", 256, "OpenMAX H.263 Video Decoder",
     "Codec/Decoder/Video", "Decode H.263 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_17,
     G_N_ELEMENTS(stock_templates_17)},
    {"omxh264dec", "GstOMXH264Dec-omxh264dec", 256, "OpenMAX H.264 Video Decoder",
     "Codec/Decoder/Video", "Decode H.264 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_18,
     G_N_ELEMENTS(stock_templates_18)},
    {"omxmvcdec", "GstOMXMVCDec-omxmvcdec", 257, "OpenMAX MVC Video Decoder", "Codec/Decoder/Video",
     "Decode MVC video streams", "MStar Semiconductor Inc", stock_templates_19,
     G_N_ELEMENTS(stock_templates_19)},
    {"omxmjpegdec", "GstOMXMJPEGDec-omxmjpegdec", 256, "OpenMAX MJPEG Video Decoder",
     "Codec/Decoder/Video", "Decode MJPEG video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_20,
     G_N_ELEMENTS(stock_templates_20)},
    {"omxwmvdec", "GstOMXWMVDec-omxwmvdec", 256, "OpenMAX WMV Video Decoder", "Codec/Decoder/Video",
     "Decode WMV video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_21, G_N_ELEMENTS(stock_templates_21)},
    {"omxvc1dec", "GstOMXVC1Dec-omxvc1dec", 256, "OpenMAX VC1 Video Decoder", "Codec/Decoder/Video",
     "Decode VC1 video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_22, G_N_ELEMENTS(stock_templates_22)},
    {"omxdivx3dec", "GstOMXDIVX3Dec-omxdivx3dec", 256, "OpenMAX DIVX 3 Video Decoder",
     "Codec/Decoder/Video", "Decode DIVX 3 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_23,
     G_N_ELEMENTS(stock_templates_23)},
    {"omxdivx4dec", "GstOMXDIVX4Dec-omxdivx4dec", 256, "OpenMAX DIVX 4 Video Decoder",
     "Codec/Decoder/Video", "Decode DIVX 4 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_24,
     G_N_ELEMENTS(stock_templates_24)},
    {"omxrvdec", "GstOMXRVDec-omxrvdec", 256, "OpenMAX RV Video Decoder", "Codec/Decoder/Video",
     "Decode RV video streams", "MStar", stock_templates_25, G_N_ELEMENTS(stock_templates_25)},
    {"omxavsdec", "GstOMXAVSDec-omxavsdec", 256, "OpenMAX AVS Video Decoder", "Codec/Decoder/Video",
     "Decode AVS video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_26, G_N_ELEMENTS(stock_templates_26)},
    {"omxvp8dec", "GstOMXVP8Dec-omxvp8dec", 256, "OpenMAX VP8 Video Decoder", "Codec/Decoder/Video",
     "Decode VP8 video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_27, G_N_ELEMENTS(stock_templates_27)},
    {"omxvp9dec", "GstOMXVP9Dec-omxvp9dec", 256, "OpenMAX VP9 Video Decoder", "Codec/Decoder/Video",
     "Decode VP9 video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_28, G_N_ELEMENTS(stock_templates_28)},
    {"omxhevcdec", "GstOMXHEVCDec-omxhevcdec", 256, "OpenMAX HEVC Video Decoder",
     "Codec/Decoder/Video", "Decode HEVC video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_29,
     G_N_ELEMENTS(stock_templates_29)},
    {"omxflvcdec", "GstOMXFLVDec-omxflvcdec", 256, "OpenMAX FLV Video Decoder",
     "Codec/Decoder/Video", "Decode FLV video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_30,
     G_N_ELEMENTS(stock_templates_30)},
    {"omxopusdec", "GstOMXOPUSDec-omxopusdec", 256, "OpenMAX OPUS Audio Decoder",
     "Codec/Decoder/Audio", "Decode OPUS audio streams", "MStar Semiconductor Inc",
     stock_templates_31, G_N_ELEMENTS(stock_templates_31)},
};
