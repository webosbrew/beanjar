#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# An automatic channel scan by Luna on a set with our tuner, in the guest as root:
#   scan.sh [TIMEOUT_S [WATCH_IDS]]
# Keeps utp.broadcast/open (purpose SCAN) subscribed, starts utp.channel/scan/startAutoScan with
# its broadcastId and follows it until its status says autoScanning false or TIMEOUT_S (default
# 3600). Then asks iepg for the channel list and the current events in the forms utp and Live TV
# use. Prints KEY=VALUE lines (scan_s, channels, events, channel=<number> <name> <id>,
# event=<id> <title>, crashes_before and crashes: crashd's reports as <process>.<pid>, as
# tests/regress/tv.sh lists them) and the raw answers after "--- raw"; it judges nothing
# (tests/regress/tuner/run-scan.py does).
#
# The passes are fixed by the region (US: terrestrial digital, terrestrial analogue, cable digital,
# cable analogue; legacy-broadcast-atsc ignores setAutoScanChannelType; Japan: terrestrial digital
# alone); a DVB set (Germany) runs the digital passes of the media setAutoScanChannelType names,
# below. Our lineups are digital, so each other pass is skipped as it starts, as the stock app's
# Skip button does (scan/skipAutoScan): about 40 s instead of 20 minutes under TCG. ALL=1 runs every
# pass; PASSES names the passes kept, the source types without INPUTSOURCE_ (default
# TERRESTRIAL_DIGITAL; run-scan.py keeps CABLE_DIGITAL too on ATSC and DVB boards).
#
# WATCH_IDS: the channelIds watched after the scan, an extended regular expression for a whole
# "channelId":"..." pair; by default each US RF's first service (..._1_0_0_0). A Japanese set
# (run-scan.py: '"channelId":"1_[^"]*"', terrestrial digital)
# lists its satellite presets too, which are not watched; a DVB set's digital channels are watched
# each ('"channelId":"[13]_[^"]*"'). They are watched in channelId order (the source type first:
# 1 terrestrial, 3 cable), so Live TV is left on the last one.
#
# A service just started answers before it is ready: utp.broadcast/open "No resource" (-106) for
# about 10 s, startAutoScan nothing at all, or a scan that never starts a pass. All are retried
# until READY_WAIT (default 600) s after the start; ready_s is how long it took until a pass
# started, start_tries the startAutoScan calls.
TIMEOUT=${1:-3600}
WATCH_IDS=${2:-'"channelId":"[^"]*_1_0_0_0"'}
# seconds since boot: the set's clock jumps when it takes the broadcast's time (STT)
mono() { cut -d. -f1 /proc/uptime; }
READY_WAIT=${READY_WAIT:-600}
PASSES=${PASSES:-TERRESTRIAL_DIGITAL}
t0=$(mono)
L="luna-send -n 1 -w 30000"
U=luna://com.webos.service.utp.channel/scan
OUT=/tmp/scan-open.out
LOG=/tmp/scan-progress.log
rm -f "$OUT" "$LOG"
crash_list() {
	ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' '
}
echo "crashes_before=$(crash_list)"
# a broadcastId from utp.broadcast/open (purpose SCAN), kept subscribed in the background
open_scan() {
	ID=
	while [ $(($(mono) - t0)) -lt "$READY_WAIT" ]; do
		luna-send -i luna://com.webos.service.utp.broadcast/open \
			'{"subscribe":true,"options":{"appId":"com.webos.app.channelsetting","windowId":"","purpose":"SCAN"}}' \
			</dev/null > "$OUT" 2>&1 &
		OPEN=$!
		# its answer, for up to 3 s (the open of a service just started takes its time or fails)
		for _ in 1 2 3; do
			ID=$(sed -n 's/.*"broadcastId": *"\([^"]*\)".*/\1/p' "$OUT" | head -1)
			[ -n "$ID" ] && break
			sleep 1
		done
		[ -n "$ID" ] && return 0
		kill $OPEN 2>/dev/null
		sleep 2
	done
	return 1
}
# a scan has started when its first pass is pushed (getAutoScanSourceOrderStatus) and the frontends
# tune (dtv_soc counts their tunes): one started while utp-atsc is still coming up (the open above
# launches it) answers startAutoScan and then stays at autoScanning true with no pass; on a new VM's
# first boot legacy-broadcast-arib, still setting up its database, fails the start ("interface call
# error") after utp has answered it and pushed the pass, which then ends with no tune and no channel.
# Such a start is stopped and made again.
tunes() { sed -n 's/^tunes \([0-9]*\).*/\1/p' /proc/dtv_soc; }
source_type() {
	tr -d '\n ' < /tmp/scan-source.out | grep -o '"currentScanSourceType":"[A-Z_]*"' | tail -1 |
		sed 's/.*:"\(.*\)"/\1/'
}
# Live TV in front keeps the tuner: a Japanese set's scan then runs for minutes and tunes nothing
# (W22O queue's ARIB board, a set that already had a channel), as if the stock channel settings app,
# which takes the front, had not. Closed before each start: the boot launches it while the service
# is still coming up, after a close made at the beginning. It is launched again for the watch below.
# The close answers before Live TV's broadcast is released: on W20H a start made at once was
# stopped by that release a few milliseconds later ("State is changed during next scan", then
# startAutoScan's "interface call error"), and the pass ended with no tune. So the start waits until
# Live TV has gone, and a little more for its release. A start that fails so is worse than lost:
# utp keeps that start's getAutoScanStatus subscription after its broadcast is closed, and the next
# scan's autoScanning true reaches it and aborts utp-dvb (W21P's DVB board: TVScanner::
# onAutoScanStatusChanged asks TVResourceManager::watchRemove for the closed broadcast, which throws
# "No resource", uncaught; docs/research/tuner-emulation.md). run-scan.py fails on such a crash.
close_livetv() {
	$L luna://com.webos.service.applicationmanager/closeByAppId '{"id":"com.webos.app.livetv"}' </dev/null >/dev/null 2>&1
	n=0
	while [ $n -lt 15 ] && $L luna://com.webos.service.applicationmanager/running '{}' </dev/null 2>/dev/null |
		grep -q '"com.webos.app.livetv"'; do
		sleep 1
		n=$((n + 1))
	done
	# a duration: the release of Live TV's broadcast by the services has no answer to wait for
	sleep 3
}
# a DVB set scans the media its scan channel type names (terrestrial by default, as the first-use
# wizard leaves it): cable too when the cable pass is kept. legacy-broadcast-atsc answers and keeps
# to its region's passes.
case " $PASSES " in *" CABLE_DIGITAL "*) cable=true ;; *) cable=false ;; esac
$L $U/setAutoScanChannelType "{\"scanChannelType\":{\"terrestrial\":true,\"cable\":$cable,\"satellite\":false}}" </dev/null >/dev/null 2>&1
# and its cable scan digital only (as its terrestrial one is by default): a cable analogue pass,
# skipped as it starts, left the scan hanging (W21P's DVB board, autoScanning true, no tune for
# 10 minutes). Its four fields, or it cannot take them apart.
$L $U/setDvbCableScanOption '{"scanOption":{"supportSkipScrambleProgram":true,"supportDigitalOnly":true,"digitalOnly":true,"skipScrambleProgram":false}}' </dev/null >/dev/null 2>&1
tries=0
START=
while :; do
	open_scan || {
		echo "ready_s=$(($(mono) - t0))"
		echo "crashes=$(crash_list)"
		echo "error=no broadcastId"
		cat "$OUT"
		exit 1
	}
	B="{\"broadcastId\":\"$ID\"}"
	# the pass in progress: pushed by a subscription when it changes (nowNextSourceInfo)
	luna-send -i $U/getAutoScanSourceOrderStatus "{\"broadcastId\":\"$ID\",\"subscribe\":true}" \
		</dev/null > /tmp/scan-source.out 2>&1 &
	SOURCE=$!
	tries=$((tries + 1))
	close_livetv
	tunes0=$(tunes)
	START=$($L $U/startAutoScan "$B" </dev/null 2>&1 | tr -d '\n ')
	scan_start=$(mono)
	if echo "$START" | grep -q '"returnValue":true'; then
		while { [ -z "$(source_type)" ] || [ "$(tunes)" = "$tunes0" ]; } &&
			[ $(($(mono) - scan_start)) -lt "${PASS_WAIT:-90}" ]; do
			sleep 2
		done
		[ -n "$(source_type)" ] && [ "$(tunes)" != "$tunes0" ] && break
		$L $U/stopAutoScan "$B" </dev/null >/dev/null 2>&1
	fi
	kill $SOURCE $OPEN 2>/dev/null
	if [ $(($(mono) - t0)) -ge "$READY_WAIT" ]; then
		echo "ready_s=$(($(mono) - t0))"
		echo "start_tries=$tries"
		echo "crashes=$(crash_list)"
		echo "error=no scan pass started, or no tune, in $READY_WAIT s: $START"
		exit 1
	fi
	sleep 10
done
echo "broadcastId=$ID"
echo "ready_s=$(($(mono) - t0))"
echo "start_tries=$tries"
echo "start=$START"
skipped=
while :; do
	sleep 5
	now=$(mono)
	A=$($L $U/getAutoScanStatus "$B" </dev/null | tr -d '\n ')
	src=$(source_type)
	echo "t=$((now - scan_start)) $A $src" >> "$LOG"
	echo "$A" | grep -q '"autoScanning":false' && [ $((now - scan_start)) -gt 10 ] && break
	[ $((now - scan_start)) -ge "$TIMEOUT" ] && { echo "timeout=1"; break; }
	if [ -z "$ALL" ] && [ -n "$src" ] && ! echo " $PASSES " | grep -q " ${src#INPUTSOURCE_} " &&
		[ "$src" != "$skipped" ]; then
		echo "skip $src at t=$((now - scan_start)): $($L $U/skipAutoScan "$B" </dev/null | tr -d '\n ')" >> "$LOG"
		echo "skipped=$src"
		skipped=$src
	fi
done
echo "scan_s=$(( $(mono) - scan_start ))"
echo "status=$A"
kill $SOURCE $OPEN 2>/dev/null
I=luna://com.webos.service.iepg
# the list as iepg has it once the scan has ended: read until two reads (1 s apart) agree, for at
# most 30 s (the scan's last channels reach iepg a moment after autoScanning goes false)
CH=
for _ in $(seq 30); do
	prev=$CH
	CH=$($L $I/getChannelList '{"channelGroup":"All","channelMode":"Tuner","dataType":0,"sort":0}' </dev/null | tr -d '\n')
	[ -n "$prev" ] && [ "$CH" = "$prev" ] && echo "$CH" | grep -q '"channelId"' && break
	sleep 1
done
# channelNumber, channelName and channelId of each entry, in the order iepg gives them
echo "$CH" | sed 's/},{"channelNumber"/}\n{"channelNumber"/g' | sed -n \
	's/.*"channelNumber":"\([^"]*\)".*"channelName":"\([^"]*\)".*"channelId":"\([^"]*\)".*/channel=\1 \2 \3/p'
IDS=$(echo "$CH" | grep -o '"channelId":"[^"]*"' | sed 's/"channelId"://' | sort -u | tr '\n' ',' | sed 's/,$//')
echo "channels=$(echo "$CH" | grep -o '"channelId":"[^"]*"' | sort -u | wc -l)"
# A set reads the guide (EIT/ETT) only of the RF channel it is tuned to, and a scan reads no
# guide: watch the first channel of each RF in Live TV, as someone flicking through would, until
# iepg has its current event (legacy-broadcast puts them into com.webos.epgdb). A watch needs
# Live TV in the foreground (tvrm grants the resources to the foreground app only).
$L luna://com.webos.service.applicationmanager/launch '{"id":"com.webos.app.livetv"}' </dev/null >/dev/null
# Live TV in front (at most 10 s), as the watch below needs
for _ in $(seq 10); do
	$L luna://com.webos.service.applicationmanager/getForegroundAppInfo '{}' </dev/null 2>/dev/null |
		grep -q '"appId": *"com.webos.app.livetv"' && break
	sleep 1
done
luna-send -i luna://com.webos.service.utp.broadcast/open \
	'{"subscribe":true,"options":{"appId":"com.webos.app.livetv","windowId":"","purpose":"WATCH"}}' \
	</dev/null > /tmp/scan-watch.out 2>&1 &
WATCH=$!
for _ in 1 2 3 4 5; do
	WID=$(sed -n 's/.*"broadcastId": *"\([^"]*\)".*/\1/p' /tmp/scan-watch.out | head -1)
	[ -n "$WID" ] && break
	sleep 1
done
for cid in $(echo "$CH" | grep -oE "$WATCH_IDS" | sed 's/"channelId":"\(.*\)"/\1/' | sort -u); do
	w0=$(mono)
	r=$($L luna://com.webos.service.utp.broadcast/changeChannel "{\"broadcastId\":\"$WID\",\"channelId\":\"$cid\"}" </dev/null | tr -d '\n ')
	while [ $(($(mono) - w0)) -lt "${EPG_WAIT:-120}" ]; do
		sleep 5
		$L luna://com.webos.service.iepg/getCurrentEventList "{\"channelId\":[\"$cid\"],\"dataType\":0,\"sort\":0}" </dev/null |
			grep -q '"programName"' && break
	done
	echo "watched=$cid $(($(mono) - w0))s $(echo "$r" | sed -n 's/.*"returnValue":\([a-z]*\).*/\1/p')"
done
kill $WATCH 2>/dev/null
EV=$($L $I/getCurrentEventList "{\"channelId\":[$IDS],\"dataType\":0,\"sort\":0}" </dev/null | tr -d '\n')
# each entry's channelId, signalChannelId and programName, in an order that differs by set (a
# DVB set's programName comes before its signalChannelId): an entry ends where one of the three
# comes again. A Japanese and a DVB set's channelId is empty: its signalChannelId (ARIB
# ONID_SVCID_TSID, DVB TSID_SVCID_ONID) is the tail of the channel's channelId.
echo "$EV" | grep -oE '"(channelId|signalChannelId|programName)":"[^"]*"' |
	awk -F'"' 'function flush() { if (p != "") print "event=" (c != "" ? c : s) " " p; c = s = p = ""; seen = "" }
		index(seen, " " $2 " ") { flush() } { seen = seen " " $2 " " }
		$2 == "channelId" { c = $4 } $2 == "signalChannelId" { s = $4 } $2 == "programName" { p = $4 }
		END { flush() }'
echo "events=$(echo "$EV" | sed -n 's/.*"programListCount":\([0-9]*\).*/\1/p')"
echo "crashes=$(crash_list)"
echo "--- raw"
echo "channel_list=$(echo "$CH" | cut -c1-6000)"
echo "event_list=$(echo "$EV" | cut -c1-6000)"
