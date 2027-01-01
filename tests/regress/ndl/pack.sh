#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Pack the direct media check app (app/, build/tests/regress/ndl/ndlcheck, a 10 s 720p30 H.264 clip
# with access unit delimiters and a QR code in every picture, and its sound with DTMF marks as raw
# PCM and as AAC, for NDL Esplayer; and 5.1 Opus with a tone per channel, for the digital output's
# checks and the layout ones; and stereo Opus) with ares-package into OUT_DIR, for the guest's dev/install:
#   tests/regress/ndl/pack.sh OUT_DIR      (after scripts/build.sh guest; prints the .ipk's path)
set -e
top=$(cd "$(dirname "$0")/../../.." && pwd)
out=$1
[ -n "$out" ] || { echo "usage: $0 OUT_DIR" >&2; exit 2; }
tool=$(command -v ares-package || echo "$HOME/.cargo/bin/ares-package")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp -r "$top/tests/regress/ndl/app" "$tmp/app"
cp "$top/build/tests/regress/ndl/ndlcheck" "$tmp/app/"
# testsrc2 with a QR code bj:ndl:<frame> in every picture and DTMF track 20 every second
# (host/core/beanjar/mediacode.py; qrencode), sized to be read in the run's 960x540 captures
python3 "$top/host/core/beanjar/mediacode.py" clip "$tmp/raw.mkv" --stream ndl --number 20 \
	--size 1280x720 --fps 30 --seconds 10 --shown 540
ffmpeg -loglevel error -i "$tmp/raw.mkv" -map 0:v -c:v libx264 -profile:v main \
	-pix_fmt yuv420p -g 30 -bf 0 -bsf:v h264_metadata=aud=insert -f h264 "$tmp/app/clip.h264"
ffmpeg -loglevel error -i "$tmp/raw.mkv" -map 0:a -c:a pcm_s16le -ar 48000 -ac 2 -f s16le \
	"$tmp/app/clip.pcm"
ffmpeg -loglevel error -i "$tmp/raw.mkv" -map 0:a -c:a aac -b:a 192k -ar 48000 -ac 2 -f adts \
	"$tmp/app/clip.aac"
# 5.1 Opus, FL FR FC LFE BL BR each a tone of its own at -30 dBFS (tvsuite.DOUT_TONES), as
# length-prefixed packets
a=0.0316228
expr=
for f in 440 550 660 60 880 1100; do expr="$expr${expr:+|}$a*sin(2*PI*$f*t)"; done
ffmpeg -loglevel error -f lavfi -i "aevalsrc=$expr:c=5.1:s=48000:d=10" -c:a libopus -b:a 510k \
	-mapping_family 1 -frame_duration 20 "$tmp/clip.ogg"
python3 "$top/tests/regress/ndl/opus-units.py" "$tmp/clip.ogg" "$tmp/app/clip.opus"
# stereo, FL 440 Hz and FR 550 Hz, for ndl2-opus-st
ffmpeg -loglevel error -f lavfi -i "aevalsrc=$a*sin(2*PI*440*t)|$a*sin(2*PI*550*t):c=stereo:s=48000:d=10" \
	-c:a libopus -b:a 192k -mapping_family 0 -frame_duration 20 "$tmp/clip20.ogg"
python3 "$top/tests/regress/ndl/opus-units.py" "$tmp/clip20.ogg" "$tmp/app/clip20.opus"
mkdir -p "$out"
"$tool" -o "$out" "$tmp/app" >&2
ls "$out"/com.example.ndlcheck_*.ipk
