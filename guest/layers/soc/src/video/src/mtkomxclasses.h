// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The decoder classes of MediaTek's libgstomx.so on W15L (gst-omx 1.2.0 over the OpenMAX IL core in
 * libmtal.so), by the type-name gstomx.conf gives each factory: their kind, metadata and pad
 * templates as gst-inspect-1.0 lists the stock factories in the live guest (W15L 03.31.00).
 * mtkomx.c registers a factory for each section of the firmware's gstomx.conf whose type-name is
 * here; the two sinks (GstOMXMTKVideoSink, GstOMXMTKAudioSink) are mtkomx.c's own. */
{"GstOMXMTKAACDec",
 OMX_AUDIO_DEC,
 "OpenMAX AAC Audio Decoder",
 "Decode AAC audio streams",
 "Caoping Hu <caoping.hu@mediatek.com>",
 "audio/mpeg, mpegversion={ 2, 4 }, stream-format={ raw, adts, adif, loas }, rate=[ 8000, 48000 ], "
 "channels=[ 0, 9 ], framed=true",
 "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
 "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, U24BE, "
 "S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKAC3Dec",
     OMX_AUDIO_DEC,
     "OpenMAX AC3 Audio Decoder",
     "Decode AC3 audio streams",
     "Jiasheng Tan <jiasheng.tan@mediatek.com>",
     "audio/x-ac3, channels=[ 1, 6 ], rate=[ 4000, 96000 ]; audio/x-eac3; audio/x-private1-ac3; "
     "audio/ac3",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKADPCMIMADec",
     OMX_AUDIO_DEC,
     "OpenMAX ADPCM IMAGE Audio Decoder",
     "Decode ADPCM IMAGE audio streams",
     "Jun Gu <jun.gu@mediatek.com>",
     "audio/x-adpcm, layout=dvi, rate=[ 4000, 96000 ], channels=[ 1, 2 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKADPCMMSDec",
     OMX_AUDIO_DEC,
     "OpenMAX ADPCM MS Audio Decoder",
     "Decode ADPCM MS audio streams",
     "Jun Gu <jun.gu@mediatek.com>",
     "audio/x-adpcm, layout=microsoft, rate=[ 4000, 96000 ], channels=[ 1, 2 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKAMRNBDec",
     OMX_AUDIO_DEC,
     "OpenMAX AMR-NB Audio Decoder",
     "Decode AMR-NB audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/AMR, channels=[ 1, 2 ], rate=[ 4000, 96000 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKAMRWBDec",
     OMX_AUDIO_DEC,
     "OpenMAX AMR-WB Audio Decoder",
     "Decode AMR-WB audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/AMR-WB, channels=[ 1, 2 ], rate=[ 4000, 96000 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKAVSDec",
     OMX_VIDEO_DEC,
     "OpenMAX AVS Video Decoder",
     "Decode AVS video streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "video/x-gst_ff-avs, width=[ 16, 4096 ], height=[ 16, 4096 ]; video/x-cavs",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKDTSDec",
     OMX_AUDIO_DEC,
     "OpenMAX DTS Audio Decoder",
     "Decode DTS audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-dts; audio/x-private1-dts",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKH263Dec",
     OMX_VIDEO_DEC,
     "OpenMAX H.263 Video Decoder",
     "Decode H.263 video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/x-flash-video; video/x-h263, variant=itu, parsed=true, width=[ 1, 2147483647 ], "
     "height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKH264Dec",
     OMX_VIDEO_DEC,
     "OpenMAX H.264 Video Decoder",
     "Decode H.264 video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/x-h264, parsed=true, alignment=au, stream-format={ byte-stream, avc }, width=[ 0, "
     "2147483647 ], height=[ 0, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKH265Dec",
     OMX_VIDEO_DEC,
     "OpenMAX H.265 Video Decoder",
     "Decode H.265 video streams",
     "Yulong Jin <yulong.jin@mediatek.com>",
     "video/x-h265, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKLPCMDec",
     OMX_AUDIO_DEC,
     "OpenMAX LPCM Audio Decoder",
     "Decode LPCM audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-private1-lpcm; audio/x-private-ts-lpcm; audio/x-lpcm",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKMJPEGDec",
     OMX_VIDEO_DEC,
     "OpenMAX MJPEG Video Decoder",
     "Decode MJPEG video streams",
     "Yulong Jin <yulong.jin@mediatek.com>",
     "image/jpeg, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKMP2Dec",
     OMX_AUDIO_DEC,
     "OpenMAX MP2 Audio Decoder",
     "Decode MP2 audio streams",
     "Jiasheng Tan <jiasheng.tan@mediatek.com>",
     "audio/mpeg, mpegversion=[ 1, 2 ], layer=2, rate=[ 8000, 96000 ], channels=[ 1, 2 ], "
     "parsed=true",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKMP3Dec",
     OMX_AUDIO_DEC,
     "OpenMAX MP3 Audio Decoder",
     "Decode MP3 audio streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "audio/mpeg, mpegversion=1, layer=3, mpegaudioversion=[ 1, 3 ], rate=[ 8000, 48000 ], "
     "channels=[ 1, 2 ], parsed=true",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKMPEG2VideoDec",
     OMX_VIDEO_DEC,
     "OpenMAX MPEG2 Video Decoder",
     "Decode MPEG2 video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/mpeg, mpegversion=[ 1, 2 ], systemstream=false, parsed=true, width=[ 1, 2147483647 ], "
     "height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKMPEG4VideoDec",
     OMX_VIDEO_DEC,
     "OpenMAX MPEG4 Video Decoder",
     "Decode MPEG4 video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/mpeg, mpegversion=4, systemstream=false, width=[ 16, 4096 ], height=[ 16, 4096 ]; "
     "video/x-divx, divxversion=[ 3, 5 ], width=[ 16, 4096 ], height=[ 16, 4096 ]; video/x-xvid, "
     "width=[ 16, 4096 ], height=[ 16, 4096 ]; video/x-3ivx, width=[ 16, 4096 ], height=[ 16, 4096 "
     "]; video/x-msmpeg, width=[ 16, 4096 ], height=[ 16, 4096 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKRADec",
     OMX_AUDIO_DEC,
     "OpenMAX COOK Audio Decoder",
     "Decode COOK audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-pn-realaudio, channels=[ 1, 2 ], rate=[ 4000, 96000 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKRVDec",
     OMX_VIDEO_DEC,
     "OpenMAX RV Video Decoder",
     "Decode RV video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/x-pn-realvideo, width=[ 16, 4096 ], height=[ 16, 4096 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKVORBISDec",
     OMX_AUDIO_DEC,
     "OpenMAX VORBIS Audio Decoder",
     "Decode VORBIS audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-vorbis, channels=[ 1, 8 ], rate=[ 8000, 96000 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKVP6Dec",
     OMX_VIDEO_DEC,
     "OpenMAX VP6 Video Decoder",
     "Decode VP6 video streams",
     "Caoping Hu <caoping.hu@mediatek.com>",
     "video/x-vp6, width=[ 16, 4096 ], height=[ 16, 4096 ]; video/x-vp6-flash",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKVP8Dec",
     OMX_VIDEO_DEC,
     "OpenMAX VP8 Video Decoder",
     "Decode VP8 video streams",
     "Yulong Jin <yulong.jin@mediatek.com>",
     "video/x-vp8, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
    {"GstOMXMTKWMA10Dec",
     OMX_AUDIO_DEC,
     "OpenMAX WMA10 Audio Decoder",
     "Decode WMA10 audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-wma, channels=[ 1, 6 ], rate=[ 4000, 48000 ], wmaversion=3, block_align=[ 0, "
     "2147483647 ], bitrate=[ 0, 2147483647 ], word_size=[ 0, 2147483647 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKWMADec",
     OMX_AUDIO_DEC,
     "OpenMAX WMA Audio Decoder",
     "Decode WMA audio streams",
     "Liang Zhang <liang.zhang@mediatek.com>",
     "audio/x-wma, channels=[ 1, 2 ], rate=[ 4000, 96000 ], wmaversion=2, block_align=[ 0, "
     "2147483647 ], bitrate=[ 0, 2147483647 ]",
     "audio/x-raw, rate=48000, channels=[ 1, 16 ], format={ S8, U8, S16LE, S16BE, U16LE, U16BE, "
     "S24_32LE, S24_32BE, U24_32LE, U24_32BE, S32LE, S32BE, U32LE, U32BE, S24LE, S24BE, U24LE, "
     "U24BE, S20LE, S20BE, U20LE, U20BE, S18LE, S18BE, U18LE, U18BE, F32LE, F32BE, F64LE, F64BE }"},
    {"GstOMXMTKWMVDec",
     OMX_VIDEO_DEC,
     "OpenMAX IL WMV Video decoder",
     "Decodes video in WMV format with OpenMAX IL",
     "Yulong Jin <yulong.jin@mediatek.com>",
     "video/x-wmv, width=[ 1, 4096 ], height=[ 1, 2147483647 ]",
     "video/x-raw, width=[ 1, 2147483647 ], height=[ 1, 2147483647 ], framerate=[ 0/1, "
     "2147483647/1 ]"},
