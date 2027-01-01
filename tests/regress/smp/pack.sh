#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Pack the SMP check app (app/, build/tests/regress/smp/smpcheck, an 8 s 720p30 H.264 clip with access
# unit delimiters and a QR code in every picture; and for the Opus layout checks 5.1 and stereo Opus
# with a tone per channel, each with its stream header, the 5.1 one also with its mapping in WAVE
# order) with ares-package into OUT_DIR, for the guest's dev/install:
#   tests/regress/smp/pack.sh OUT_DIR      (after scripts/build.sh guest; prints the .ipk's path)
set -e
top=$(cd "$(dirname "$0")/../../.." && pwd)
out=$1
[ -n "$out" ] || { echo "usage: $0 OUT_DIR" >&2; exit 2; }
tool=$(command -v ares-package || echo "$HOME/.cargo/bin/ares-package")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -r "$top/tests/regress/smp/app" "$tmp/app"
cp "$top/build/tests/regress/smp/smpcheck" "$tmp/app/"
# testsrc2 with a QR code bj:smp:<frame> in every picture (host/core/beanjar/mediacode.py; qrencode),
# sized to be read in the run's 960x540 captures of the full-screen video
python3 "$top/host/core/beanjar/mediacode.py" clip "$tmp/raw.mkv" --stream smp --size 1280x720 \
	--fps 30 --seconds 8 --shown 540 --no-sound
ffmpeg -loglevel error -i "$tmp/raw.mkv" -c:v libx264 -profile:v main \
	-pix_fmt yuv420p -g 30 -bf 0 -bsf:v h264_metadata=aud=insert -f h264 "$tmp/app/clip.h264"
# 10 s, each channel a tone of its own at -30 dBFS (tvsuite.OPUS_TONES), FL FR FC LFE BL BR and FL FR
opus() { # opus NAME LAYOUT FAMILY FREQUENCY...
	name=$1 layout=$2 family=$3
	shift 3
	expr=
	for f in "$@"; do expr="$expr${expr:+|}0.0316228*sin(2*PI*$f*t)"; done
	ffmpeg -loglevel error -f lavfi -i "aevalsrc=$expr:c=$layout:s=48000:d=10" -c:a libopus \
		-b:a 510k -mapping_family "$family" -frame_duration 20 "$tmp/$name.ogg"
	python3 "$top/tests/regress/ndl/opus-units.py" "$tmp/$name.ogg" "$tmp/app/$name.opus" \
		"$tmp/app/$name.head"
}
opus opus51 5.1 1 440 550 660 60 880 1100
opus opus20 stereo 0 440 550
python3 "$top/tests/regress/ndl/opus-units.py" "$tmp/opus51.ogg" "$tmp/app/opus51.opus" \
	"$tmp/app/wav51.head" 014523
mkdir -p "$out"
"$tool" -o "$out" "$tmp/app" >&2
ls "$out"/com.example.smpcheck_*.ipk
