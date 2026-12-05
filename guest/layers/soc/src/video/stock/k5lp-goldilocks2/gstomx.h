// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* Written by scripts/media-stock-tables from 05.40.97.01-HE_DTV_W19P_AFADABAA's
 * /usr/lib/gstreamer-1.0/libgstomx.so (plugin omx), read by its own GStreamer: do not edit. */
static const char stock_caps_0[] =
    "video/x-raw(memory:dvo), format=(string){ NV12, BGRA }, width=(int)[ 0, 2147483647 ], "
    "height=(int)[ 0, 2147483647 ], framerate=(fraction)[ 0/1, 2147483647/1 ]; video/x-raw, "
    "width=(int)[ 0, 2147483647 ], height=(int)[ 0, 2147483647 ], framerate=(fraction)[ 0/1, "
    "2147483647/1 ]";
static const char stock_caps_1[] =
    "audio/x-raw, rate=(int)[ 1, 2147483647 ], channels=(int)[ 1, 16 ], layout=(string){ "
    "interleaved, non-interleaved }, format=(string){ S8, U8, S16LE, S16BE, U16LE, U16BE, "
    "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
    "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }";
static const struct stock_template stock_templates_0[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/mpeg"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_1[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h263, variant=(string)itu, parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_2[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-h264"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_3[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-vp8, width=(int)[ 0, 1920 ], height=(int)[ 0, 1088 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_4[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "image/jpeg, width=(int)[ 0, 1920 ], height=(int)[ 0, 1120 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_5[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-wmv, wmvversion=(int)3, format=(string){ WMV3, WVC1, WMVA }, width=(int)[ 0, 1920 ], "
     "height=(int)[ 0, 1088 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_6[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-pn-realvideo, width=(int)[ 0, 1920 ], height=(int)[ 0, 1088 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_7[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h265, parsed=(boolean)true, alignment=(string)au, stream-format=(string){ hvc1, "
     "hev1, byte-stream }, width=(int)[ 0, 4096 ], height=(int)[ 0, 2304 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_8[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-avs, parsed=(boolean)true, alignment=(string)au, stream-format=(string)byte-stream, "
     "width=(int)[ 0, 1920 ], height=(int)[ 0, 1088 ]; video/x-cavs, format=(string)avs2"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_9[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-vp9, width=(int)[ 0, 4096 ], height=(int)[ 0, 2304 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_10[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "video/x-flash-video, flvversion=(int)1"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_11[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "video/x-h264, width=(int)[ 0, 4096 ], height=(int)[ 0, 2304 ]; video/x-h265, width=(int)[ 0, "
     "4096 ], height=(int)[ 0, 2304 ]; video/x-wmv, wmvversion=(int)3, format=(string)WVC1, "
     "width=(int)[ 0, 1920 ], height=(int)[ 0, 1088 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_0},
};
static const struct stock_template stock_templates_12[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int)1, layer=(int)[ 1, 3 ], mpegaudioversion=(int)[ 1, 3 ], "
     "rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 2 ], parsed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_13[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int){ 2, 4 }, stream-format=(string){ raw, adts, adif, loas }, "
     "rate=(int)[ 0, 192000 ], channels=(int)[ 1, 9 ], framed=(boolean)true; audio/x-ac3, "
     "rate=(int)[ 0, 192000 ], channels=(int)[ 1, 9 ]; audio/x-eac3, rate=(int)[ 0, 192000 ], "
     "channels=(int)[ 1, 9 ]; audio/x-dts, rate=(int)[ 0, 192000 ], channels=(int)[ 1, 12 ]; "
     "audio/x-dtsh, rate=(int)[ 0, 192000 ], channels=(int)[ 1, 12 ]; audio/x-dtsl, rate=(int)[ 0, "
     "192000 ], channels=(int)[ 1, 12 ]; audio/x-dtse, rate=(int)[ 0, 192000 ], channels=(int)[ 1, "
     "12 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_14[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/mpeg, mpegversion=(int){ 2, 4 }, stream-format=(string){ raw, adts, adif, loas }, "
     "rate=(int)[ 8000, 655350 ], channels=(int)[ 0, 9 ], framed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_15[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-ac3, rate=(int)[ 8000, 48000 ], channels=(int)[ 1, 9 ]; audio/x-eac3, rate=(int)[ "
     "8000, 48000 ], channels=(int)[ 1, 9 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_16[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-wma, wmaversion=(int)[ 1, 2 ], block_align=(int)[ 0, 2147483647 ], bitrate=(int)[ 0, "
     "2147483647 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_17[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-vorbis"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_18[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-flac, rate=(int)[ 0, 96000 ], channels=(int)[ 1, 6 ], framed=(boolean)true"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_19[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS,
     "audio/x-dts, channels=(int)[ 0, 12 ], rate=(int)[ 0, 192000 ]; audio/x-dtsh, channels=(int)[ "
     "1, 12 ], rate=(int)[ 8000, 192000 ]; audio/x-dtsl, channels=(int)[ 1, 12 ], rate=(int)[ "
     "8000, 192000 ]; audio/x-dtse, channels=(int)[ 1, 12 ], rate=(int)[ 8000, 192000 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_20[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-g726"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_21[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-mulaw"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_22[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/AMR"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_23[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/AMR-WB"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_24[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/amr-wb+"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_25[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-pn-realaudio"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_26[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-opus, channels=(int)[ 1, 6 ]"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_27[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/mpeg-h"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_28[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-ac4"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_template stock_templates_29[] = {
    {"sink", GST_PAD_SINK, GST_PAD_ALWAYS, "audio/x-private2-lpcm"},
    {"src", GST_PAD_SRC, GST_PAD_ALWAYS, stock_caps_1},
};
static const struct stock_factory stock_factories[] = {
    {"omxmpegvideodec", "GstOMXMPEGVideoDec-omxmpegvideodec", 257,
     "OpenMAX MPEG2/MPEG4/XVID Video Decoder", "Codec/Decoder/Video",
     "Decode MPEG2/MPEG4/XVID video streams", "Realtek", stock_templates_0,
     G_N_ELEMENTS(stock_templates_0)},
    {"omxh263dec", "GstOMXH263Dec-omxh263dec", 257, "OpenMAX H.263 Video Decoder",
     "Codec/Decoder/Video", "Decode H.263 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_1,
     G_N_ELEMENTS(stock_templates_1)},
    {"omxh264dec", "GstOMXH264Dec-omxh264dec", 257, "OpenMAX H.264 Video Decoder",
     "Codec/Decoder/Video", "Decode H.264 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_2,
     G_N_ELEMENTS(stock_templates_2)},
    {"omxvp8dec", "GstOMXVP8Dec-omxvp8dec", 257, "OpenMAX VP8 Video Decoder", "Codec/Decoder/Video",
     "Decode VP8 video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_3, G_N_ELEMENTS(stock_templates_3)},
    {"omxmjpegdec", "GstOMXMJPEGDec-omxmjpegdec", 257, "OpenMAX MJPEG Video Decoder",
     "Codec/Decoder/Video", "Decode MJPEG video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_4,
     G_N_ELEMENTS(stock_templates_4)},
    {"omxvc1dec", "GstOMXWMVDec-omxvc1dec", 257, "OpenMAX WMV Video Decoder", "Codec/Decoder/Video",
     "Decode WMV video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_5, G_N_ELEMENTS(stock_templates_5)},
    {"omxrvdec", "GstOMXRVDec-omxrvdec", 257, "OpenMAX RV Video Decoder", "Codec/Decoder/Video",
     "Decode RV video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_6, G_N_ELEMENTS(stock_templates_6)},
    {"omxh265dec", "GstOMXH265Dec-omxh265dec", 257, "OpenMAX H.265 Video Decoder",
     "Codec/Decoder/Video", "Decode H.265 video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_7,
     G_N_ELEMENTS(stock_templates_7)},
    {"omxavsdec", "GstOMXAVSDec-omxavsdec", 257, "OpenMAX AVS Video Decoder", "Codec/Decoder/Video",
     "Decode AVS video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_8, G_N_ELEMENTS(stock_templates_8)},
    {"omxvp9dec", "GstOMXVP9Dec-omxvp9dec", 257, "OpenMAX VP9 Video Decoder", "Codec/Decoder/Video",
     "Decode VP9 video streams", "Sebastian Dröge <sebastian.droege@collabora.co.uk>",
     stock_templates_9, G_N_ELEMENTS(stock_templates_9)},
    {"omxflv1dec", "GstOMXFLV1Dec-omxflv1dec", 257, "OpenMAX Sorenson Spark Video Decoder",
     "Codec/Decoder/Video", "Decode sorenson spark video streams",
     "Sebastian Dröge <sebastian.droege@collabora.co.uk>", stock_templates_10,
     G_N_ELEMENTS(stock_templates_10)},
    {"omxautovideodec", "GstOMXAutoVideoDec-omxautovideodec", 0, "OpenMAX Video Decoder",
     "Codec/Decoder/Video", "Decode H.264/H.265/VC1 video streams", "Realtek Semiconductor Corp.",
     stock_templates_11, G_N_ELEMENTS(stock_templates_11)},
    {"omxmp3dec", "GstOMXMP3Dec-omxmp3dec", 257, "OpenMAX MP3 Audio Decoder", "Codec/Decoder/Audio",
     "Decode MP3 audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_12,
     G_N_ELEMENTS(stock_templates_12)},
    {"omxautoaudiodec", "GstOMXAutoAudioDec-omxautoaudiodec", 0, "OpenMAX Auto Audio Decoder",
     "Codec/Decoder/Audio", "Decode audio streams", "Realtek Semiconductor Corp.",
     stock_templates_13, G_N_ELEMENTS(stock_templates_13)},
    {"omxaacdec", "GstOMXAACDec-omxaacdec", 257, "OpenMAX AAC Audio Decoder", "Codec/Decoder/Audio",
     "Decode AAC audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_14,
     G_N_ELEMENTS(stock_templates_14)},
    {"omxac3dec", "GstOMXAC3Dec-omxac3dec", 257, "OpenMAX AC3 Audio Decoder", "Codec/Decoder/Audio",
     "Decode AC3 audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_15,
     G_N_ELEMENTS(stock_templates_15)},
    {"omxwmadec", "GstOMXWMADec-omxwmadec", 257, "OpenMAX WMA Audio Decoder", "Codec/Decoder/Audio",
     "Decode WMA audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_16,
     G_N_ELEMENTS(stock_templates_16)},
    {"omxvorbisdec", "GstOMXVorbisDec-omxvorbisdec", 257, "OpenMAX Vorbis Audio Decoder",
     "Codec/Decoder/Audio", "Decode Vorbis audio streams",
     "Sebastian Dröge <sebastian@centricular.com>", stock_templates_17,
     G_N_ELEMENTS(stock_templates_17)},
    {"omxflacdec", "GstOMXFLACDec-omxflacdec", 257, "OpenMAX FLAC Audio Decoder",
     "Codec/Decoder/Audio", "Decode FLAC audio streams", "Realtek Semiconductor Corp.",
     stock_templates_18, G_N_ELEMENTS(stock_templates_18)},
    {"omxdtsdec", "GstOMXDTSDec-omxdtsdec", 257, "OpenMAX DTS Audio Decoder", "Codec/Decoder/Audio",
     "Decode DTS audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_19,
     G_N_ELEMENTS(stock_templates_19)},
    {"omxg726dec", "GstOMXG726Dec-omxg726dec", 257, "OpenMAX G726 Audio Decoder",
     "Codec/Decoder/Audio", "Decode G726 audio streams", "Realtek", stock_templates_20,
     G_N_ELEMENTS(stock_templates_20)},
    {"omxg711dec", "GstOMXG711Dec-omxg711dec", 257, "OpenMAX G711 Audio Decoder",
     "Codec/Decoder/Audio", "Decode G711 audio streams", "Realtek", stock_templates_21,
     G_N_ELEMENTS(stock_templates_21)},
    {"omxamrnbdec", "GstOMXAMRNBDec-omxamrnbdec", 257, "OpenMAX AMRNB Audio Decoder",
     "Codec/Decoder/Audio", "Decode AMRNB audio streams",
     "Sebastian Dröge <sebastian@centricular.com>", stock_templates_22,
     G_N_ELEMENTS(stock_templates_22)},
    {"omxamrwbdec", "GstOMXAMRWBDec-omxamrwbdec", 257, "OpenMAX AMRWB Audio Decoder",
     "Codec/Decoder/Audio", "Decode AMRWB audio streams",
     "Sebastian Dröge <sebastian@centricular.com>", stock_templates_23,
     G_N_ELEMENTS(stock_templates_23)},
    {"omxamrwbplusdec", "GstOMXAMRWBPlusDec-omxamrwbplusdec", 257, "OpenMAX AMR-WB+ Audio Decoder",
     "Codec/Decoder/Audio", "Decode AMR-WB+ audio streams", "Ivan Lee<ivanlee@realtek.com>",
     stock_templates_24, G_N_ELEMENTS(stock_templates_24)},
    {"omxradec", "GstOMXRADec-omxradec", 257, "OpenMAX RA Audio Decoder", "Codec/Decoder/Audio",
     "Decode RA audio streams", "Sebastian Dröge <sebastian@centricular.com>", stock_templates_25,
     G_N_ELEMENTS(stock_templates_25)},
    {"omxopusdec", "GstOMXOPUSDec-omxopusdec", 257, "OpenMAX OPUS Audio Decoder",
     "Codec/Decoder/Audio", "Decode OPUS audio streams", "Realtek Semiconductor Corp.",
     stock_templates_26, G_N_ELEMENTS(stock_templates_26)},
    {"omxmpeghdec", "GstOMXMPEGHDec-omxmpeghdec", 257, "OpenMAX MPEGH Audio Decoder",
     "Codec/Decoder/Audio", "Decode MPEGH audio streams", "Realtek Semiconductor Corp.",
     stock_templates_27, G_N_ELEMENTS(stock_templates_27)},
    {"omxac4dec", "GstOMXAC4Dec-omxac4dec", 257, "OpenMAX AC4 Audio Decoder", "Codec/Decoder/Audio",
     "Decode AC4 audio streams", "Realtek Semiconductor Corp.", stock_templates_28,
     G_N_ELEMENTS(stock_templates_28)},
    {"omxlpcmdec", "GstOMXLPCMDec-omxlpcmdec", 257, "OpenMAX LPCM Audio Decoder",
     "Codec/Decoder/Audio", "Decode LPCM audio streams", "Realtek Semiconductor Corp.",
     stock_templates_29, G_N_ELEMENTS(stock_templates_29)},
};
