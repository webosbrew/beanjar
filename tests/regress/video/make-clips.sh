#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The test clips of the media checks (tests/regress/video/check-media.sh), made with the host's ffmpeg (libx264, libx265, libvpx, libmp3lame; --web also
# libsvtav1 and libopus) into OUT
# (default build/media-test). Never committed. 20 s each, testsrc2 pictures and a 1 kHz tone that
# beeps each second, except av-sync.mp4: black with a white frame and a 50 ms beep at each second
# (for WEBOS_MEDIA_PROBE=1).
#   tests/regress/video/make-clips.sh [OUT]
#   tests/regress/video/make-clips.sh --web OUT [CODEC...]
# --web: the clips of scripts/regress --tv's web step (tests/regress/lib/tvsuite.py WEB_CASES),
# 10 s at 960x540 25 fps, each with its case's name and the media time burned in over testsrc2, a QR
# code in every picture and a 1 kHz tone with DTMF marks (host/core/beanjar/mediacode.py; qrencode),
# into OUT/media/: for <video> one file per case, for MSE (tvapp's player) an
# init segment and 2 s media segments per track (ffmpeg's dash muxer), video and audio apart; for
# <audio> (mp3) the clip's sound alone; and
# OUT/media/cases.js, the page's table of them (WEB_CASES: files, MIME types, codec strings). CODEC...:
# only these codecs' clips and entries (tvsuite.WEB_CODECS, file and MSE of each); none: all.
set -eu
f() { ffmpeg -hide_banner -loglevel error -y "$@"; }
if [ "${1:-}" = --web ]; then
	OUT=${2:?usage: make-clips.sh --web OUT [CODEC...]}/media
	shift 2
	CODECS=" $* "
	# want CODEC: whether CODEC's clips are asked for (no CODEC given: all)
	want() { [ "$CODECS" = "  " ] || case $CODECS in *" $1 "*) ;; *) return 1 ;; esac; }
	TOP=$(cd "$(dirname "$0")/../../.." && pwd)
	mkdir -p "$OUT"
	cd "$OUT"
	# raw CASE N LABEL [--no-sound]: raw.mkv, the case's lossless clip (host/core/beanjar/mediacode.py):
	# testsrc2 with LABEL and the media time, a QR code bj:CASE:<frame> in every picture, sized to
	# be read in the run's captures, where the page's video is 270 lines high (tvsuite.DECODE_RECT in
	# a 960x540 capture), and a 1 kHz tone with DTMF track N's marks each second; N is the case's
	# place in tvsuite.WEB_CASES, from 1
	raw() { python3 "$TOP/host/core/beanjar/mediacode.py" clip raw.mkv --stream "$1" --number "$2" \
		--size 960x540 --fps 25 --seconds "$S" --shown 270 --label "$3" ${4:-}; }
	S=10 # s, tvsuite.DECODE_CLIP
	H264="-c:v libx264 -profile:v main -level 3.1 -pix_fmt yuv420p -g 50 -b:v 800k"
	HEVC="-c:v libx265 -x265-params log-level=error:keyint=50:min-keyint=50:level-idc=31 -pix_fmt yuv420p -tag:v hvc1 -b:v 600k"
	VP9="-c:v libvpx-vp9 -b:v 800k -g 50 -deadline realtime -cpu-used 8"
	AV1="-c:v libsvtav1 -preset 10 -g 50 -b:v 600k -pix_fmt yuv420p"
	OPUS="-c:a libopus -b:a 96k"
	AACENC="-c:a aac -b:a 96k"
	export SVT_LOG=1 # SVT-AV1 prints its banner otherwise
	# seg IN MAP NAME [webm]: IN's MAP track as NAME-init.<ext> and NAME-<n>.<ext>
	seg() {
		ext=m4s init=mp4 type=
		[ "${4:-}" = webm ] && ext=webm init=webm type="-dash_segment_type webm"
		f -i "$1" -map "$2" -c copy -f dash $type -seg_duration 2 -use_template 0 -use_timeline 0 \
			-init_seg_name "$3-init.$init" -media_seg_name "$3-\$Number\$.$ext" "$3.mpd"
		rm -f "$3.mpd"
	}
	if want h264; then
		raw file.h264 1 'file H.264+AAC' && f -i raw.mkv $H264 $AACENC -movflags +faststart file-h264.mp4
		raw mse.h264 7 'MSE H.264+AAC' && f -i raw.mkv $H264 $AACENC mse-h264.mp4
		seg mse-h264.mp4 0:v mse-h264-v; seg mse-h264.mp4 0:a mse-h264-a
	fi
	if want hevc; then
		raw file.hevc 2 'file HEVC+AAC' && f -i raw.mkv $HEVC $AACENC -movflags +faststart file-hevc.mp4
		raw mse.hevc 8 'MSE HEVC+AAC' && f -i raw.mkv $HEVC $AACENC mse-hevc.mp4
		seg mse-hevc.mp4 0:v mse-hevc-v; seg mse-hevc.mp4 0:a mse-hevc-a
	fi
	if want vp9; then
		raw file.vp9 3 'file VP9' --no-sound && f -i raw.mkv $VP9 file-vp9.webm
		raw mse.vp9 9 'MSE VP9' --no-sound && f -i raw.mkv $VP9 mse-vp9.webm
		seg mse-vp9.webm 0:v mse-vp9-v webm
	fi
	if want mpeg2; then
		raw file.mpeg2 4 'file MPEG-2+AAC TS' && f -i raw.mkv -c:v mpeg2video -b:v 1200k -g 25 $AACENC file-mpeg2.ts
	fi
	if want vp9-opus; then
		raw file.vp9-opus 5 'file VP9+Opus' && f -i raw.mkv $VP9 $OPUS file-vp9-opus.webm
		raw mse.vp9-opus 10 'MSE VP9+Opus' && f -i raw.mkv $VP9 $OPUS mse-vp9opus.webm
		seg mse-vp9opus.webm 0:v mse-vp9opus-v webm; seg mse-vp9opus.webm 0:a mse-vp9opus-a webm
	fi
	if want av1; then
		raw file.av1 6 'file AV1+Opus' && f -i raw.mkv $AV1 $OPUS file-av1.webm
		raw mse.av1 11 'MSE AV1+Opus' && f -i raw.mkv $AV1 $OPUS mse-av1.webm
		seg mse-av1.webm 0:v mse-av1-v webm; seg mse-av1.webm 0:a mse-av1-a webm
	fi
	if want mp3; then
		raw file.mp3 12 'file MP3' && f -i raw.mkv -vn -c:a libmp3lame -b:a 128k file-mp3.mp3
	fi
	rm -f mse-h264.mp4 mse-hevc.mp4 mse-vp9.webm mse-vp9opus.webm mse-av1.webm raw.mkv
	# segs NAME: the page's list of NAME's files, init first
	segs() {
		printf '["media/%s"' "$(ls "$1"-init.* | head -n 1)"
		ls "$1"-[0-9]*.* | sort -t- -k4 -n | while read -r x; do printf ',"media/%s"' "$x"; done
		printf ']'
	}
	# AV1: main profile, level 3.0 (seq_level_idx 4, which 960x540 at 25 fps fits), 8 bits
	AVC='avc1.4d401f' AAC='mp4a.40.2' HVC='hvc1.1.6.L93.B0' AV01='av01.0.04M.08'
	# ent TEXT: one entry of the table, a comma after the one before
	sep=
	ent() {
		[ -z "$sep" ] || printf ',\n'
		printf '%s' "$1"
		sep=1
	}
	{
		echo "// made by tests/regress/video/make-clips.sh --web; the web step's cases (tvsuite.WEB_CASES)"
		echo "var WEB_CASES = {"
		if want h264; then
			ent " \"file.h264\": {\"src\": \"media/file-h264.mp4\", \"mime\": \"video/mp4; codecs=\\\"$AVC, $AAC\\\"\"}"
			ent " \"mse.h264\": {\"mse\": [{\"mime\": \"video/mp4; codecs=\\\"$AVC\\\"\", \"segs\": $(segs mse-h264-v)},
   {\"mime\": \"audio/mp4; codecs=\\\"$AAC\\\"\", \"segs\": $(segs mse-h264-a)}]}"
		fi
		if want hevc; then
			ent " \"file.hevc\": {\"src\": \"media/file-hevc.mp4\", \"mime\": \"video/mp4; codecs=\\\"$HVC, $AAC\\\"\"}"
			ent " \"mse.hevc\": {\"mse\": [{\"mime\": \"video/mp4; codecs=\\\"$HVC\\\"\", \"segs\": $(segs mse-hevc-v)},
   {\"mime\": \"audio/mp4; codecs=\\\"$AAC\\\"\", \"segs\": $(segs mse-hevc-a)}]}"
		fi
		if want vp9; then
			ent " \"file.vp9\": {\"src\": \"media/file-vp9.webm\", \"mime\": \"video/webm; codecs=\\\"vp9\\\"\"}"
			ent " \"mse.vp9\": {\"mse\": [{\"mime\": \"video/webm; codecs=\\\"vp9\\\"\", \"segs\": $(segs mse-vp9-v)}]}"
		fi
		if want mpeg2; then
			ent " \"file.mpeg2\": {\"src\": \"media/file-mpeg2.ts\", \"mime\": \"video/mp2t\"}"
		fi
		if want vp9-opus; then
			ent " \"file.vp9-opus\": {\"src\": \"media/file-vp9-opus.webm\", \"mime\": \"video/webm; codecs=\\\"vp9, opus\\\"\"}"
			ent " \"mse.vp9-opus\": {\"mse\": [{\"mime\": \"video/webm; codecs=\\\"vp9\\\"\", \"segs\": $(segs mse-vp9opus-v)},
   {\"mime\": \"audio/webm; codecs=\\\"opus\\\"\", \"segs\": $(segs mse-vp9opus-a)}]}"
		fi
		if want mp3; then
			ent " \"file.mp3\": {\"src\": \"media/file-mp3.mp3\", \"mime\": \"audio/mpeg\", \"audio\": true}"
		fi
		if want av1; then
			ent " \"file.av1\": {\"src\": \"media/file-av1.webm\", \"mime\": \"video/webm; codecs=\\\"$AV01, opus\\\"\"}"
			ent " \"mse.av1\": {\"mse\": [{\"mime\": \"video/webm; codecs=\\\"$AV01\\\"\", \"segs\": $(segs mse-av1-v)},
   {\"mime\": \"audio/webm; codecs=\\\"opus\\\"\", \"segs\": $(segs mse-av1-a)}]}"
		fi
		echo
		echo "};"
	} > cases.js
	exit 0
fi
OUT=${1:-$(cd "$(dirname "$0")/../../.." && pwd)/build/media-test}
mkdir -p "$OUT"
cd "$OUT"
V() { echo "-f lavfi -i testsrc2=size=$1:rate=$2"; }
A="-f lavfi -i sine=frequency=1000:beep_factor=4:sample_rate=48000 -ac 2"
f $(V 1280x720 30) $A -t 20 -c:v libx264 -profile:v main -pix_fmt yuv420p -g 60 -c:a aac -b:a 128k -shortest h264-aac-720p.mp4
f $(V 1920x1080 30) $A -t 20 -c:v libx264 -profile:v high -pix_fmt yuv420p -g 60 -b:v 6M -c:a aac -shortest h264-aac-1080p.mp4
f $(V 1920x1080 30) $A -t 20 -c:v libx265 -x265-params log-level=error:keyint=60 -pix_fmt yuv420p -tag:v hvc1 -b:v 4M -c:a aac -shortest hevc-aac-1080p.mp4
f $(V 1920x1080 30) $A -t 20 -c:v libx265 -x265-params log-level=error:keyint=60 -pix_fmt yuv420p10le -tag:v hvc1 -b:v 4M -c:a aac -shortest hevc10-aac-1080p.mp4
f $(V 720x576 25) $A -t 20 -c:v mpeg2video -b:v 4M -c:a ac3 -shortest mpeg2-ac3.ts
f $(V 640x360 25) $A -t 20 -c:v mpeg4 -q:v 4 -c:a libmp3lame -shortest mpeg4-mp3.mp4
f $(V 640x360 25) -t 20 -c:v libvpx -b:v 1M vp8-only.webm
# one H.264 stream in TS whose size changes: 640x360, 1280x720, 640x360 (continuous timestamps)
f $(V 640x360 30) -t 6 -c:v libx264 -g 30 -f mpegts size-a.ts
f $(V 1280x720 30) -t 6 -c:v libx264 -g 30 -f mpegts size-b.ts
printf 'file size-a.ts\nfile size-b.ts\nfile size-a.ts\n' > size.txt
f -f concat -i size.txt -c copy -f mpegts h264-sizechange.ts
rm -f size-a.ts size-b.ts size.txt
f -f lavfi -i "color=black:s=640x360:r=30,drawbox=c=white:t=fill:enable='lt(mod(t\,1)\,0.03)'" \
	-f lavfi -i "aevalsrc='if(lt(mod(t\,1)\,0.05)\,0.5*sin(2*PI*1000*t)\,0)|if(lt(mod(t\,1)\,0.05)\,0.5*sin(2*PI*1000*t)\,0)':s=48000" \
	-t 20 -c:v libx264 -g 30 -pix_fmt yuv420p -c:a aac -shortest av-sync.mp4
ls -l "$OUT"
