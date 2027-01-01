#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The TV feature suite's guest side (scripts/regress --tv; docs/dev/guides/build.md, "TV feature suite"). Runs
# in webOS (tests/regress/guest.sh types `webos-enter sh /mnt/host/tests/regress/tv.sh STEP ...`)
# and gathers facts only, one "name=value" a line; tests/regress/lib/tvsuite.py judges them on the
# host against tests/regress/tv-expect/<target>.toml. Read-only but for the audio step's volume, which it
# puts back.
#   tv.sh luna-info                 the public Luna APIs LG documents for apps, tvservice's own
#                                   info calls, nyx-cmd's OSInfo and DeviceInfo, the board's words
#   tv.sh network URL NAME          the network: eth0's address and routes, the resolver, the
#                                   connection manager's status, NAME resolved, URL fetched
#   tv.sh app-launch ID PARAMS LANE SECONDS [ALSO]  sam's getAppInfo of ID (present=no: not
#                                   launched), its launch (PARAMS: its params, JSON), then
#                                   until it (or ALSO, sam's stand-in for it) is in front (LANE
#                                   graphics: sam's or the compositor's foreground; headless: in
#                                   sam's running list), front_id which, then app-state
#   tv.sh app-state LANE            the foreground (sam's and the compositor's), sam's running
#                                   list, the pids of WebAppMgr and the compositor, crash reports
#   tv.sh app-close ID SECONDS LANE sam's closeByAppId, then until ID's process is gone, app-state
#   tv.sh app-install IPK ID        appinstalld's dev/install of IPK (the devmode layer: developer
#                                   mode on), then sam's getAppInfo of ID
#   tv.sh tee LIB SSTORE TA...      the TEE through the firmware's own client (LIB, its libteec):
#                                   /dev/tee0, tests/regress/tee/tee-probe's sessions of SSTORE and the TAs
#                                   and the secure-store TA's commands (round trips), the crash
#                                   reports and those of a TEE client (TEEC_*, sstore in them)
#   tv.sh histogram SUITE           libvtcapture's histogram calls through
#                                   tests/regress/histogram/hist-probe.so preloaded into SUITE (the
#                                   firmware's vtCaptureTestSuite, which has the library's luna role),
#                                   with /var/luna/preferences/vt_devmode (the calls' caller gate) made
#                                   for the run and removed after if it was not there; the crash reports
#   tv.sh capture-screen SVC METHOD FORMAT W H  the screenshot API's executeOneShot (SVC:
#                                   tvservice's tv.capture or captureservice) of METHOD into /tmp,
#                                   its answer and time, the file copied to the share's
#                                   regress/capture/screen.FORMAT; the crash reports
#   tv.sh capture-vt SUITE W H [DUMP [NAME [TRIES]]]  libvtcapture's frame calls through
#                                   tests/regress/capture/vt-probe.so preloaded into SUITE (the
#                                   firmware's vtCaptureTestSuite): each call's return, the plane
#                                   info, the frame (packed planes) copied to regress/capture/NAME
#                                   (vt.yuv); DUMP the location, TRIES runs until one has a frame
#   tv.sh gles                      the OpenGL ES version an app gets: the gl layer's
#                                   tests/gl/gles-version (each client version, then the highest
#                                   context's renderer and extensions) and the TV's own version
#                                   (/usr/share/beanjar/gles-version, the cap)
#   tv.sh audio DIR SVC N [RB [HW]] the Audio API (SVC: its luna:// URL; RB: the read-back,
#                                   SVC/getVolume or audiod's master/getVolume): getVolume, a tone
#                                   (DIR/native.wav) through paplay and, with HW (pcm_output's
#                                   hw:C,D, "-" for none), one (DIR/hw.wav) straight to that PCM
#                                   once PulseAudio has suspended it; N volumeDown and a tone,
#                                   setMuted and a tone, then unmute and N volumeUp (no tone); the
#                                   host records (tests/regress/audio/capture.py) and judges.
#                                   Restores what it changed
#   tv.sh unmute SVC                the Audio API's setMuted false, then volumeDown and volumeUp (the
#                                   same volume; spacebuns' speaker stays muted until one) (a firmware may boot with the speaker
#                                   muted: its sound is no evidence of a media path)
#   tv.sh web-log CASE           the web step's page lines of CASE where the test app's
#                                   console reaches PmLog ("TVSUITE web CASE ..."), the media
#                                   stack's recent error lines (pipeline, uMediaServer, sinks), the
#                                   crash reports
#   tv.sh smp ID SECONDS [PARAMS]             the SMP check app (tests/regress/smp, installed as ID): sam's launch,
#                                   up to SECONDS for its summary line, its PmLog lines (smp=), sam's
#                                   closeByAppId, the crash reports
#   tv.sh ndl ID SECONDS PARAMS     the direct media check app (tests/regress/ndl, installed as ID): sam's
#                                   launch with PARAMS (its "api", and a "run" token the app logs
#                                   first), up to SECONDS for its summary line, its lines from that
#                                   token's on (ndl=), the media stack's error lines from then on
#                                   (media=), sam's closeByAppId, the crash reports
#   tv.sh acb [--mark|FIRST_LINE]   tests/regress/video/acb-timeout.sh: the log's next line number, or
#                                   whether AcbService timed out since FIRST_LINE (then acb_rc=)
# TIME_SCALE (default 1; 4 under TCG) stretches each call's limit.
scale=${TIME_SCALE:-1}
# busybox's timeout takes -t on the older firmwares, the plain number on the newer ones
if timeout -t 1 true 2>/dev/null; then T="timeout -t"; else T="timeout"; fi
# wait_line: the waits on a stream (a Luna subscription, a log's tail) rather than a sleep
. "${0%/*}/wait-line.sh"
# cs: the guest's uptime in hundredths of a second; since CS: the seconds since then (one place)
cs() { u=$(cut -d' ' -f1 /proc/uptime); echo "${u%.*}${u#*.}"; }
since() { d=$(($(cs) - $1)); echo "$((d / 100)).$((d % 100 / 10))"; }
# lq NAME URL PAYLOAD: one luna-send answer on one line
lq() {
	n=$1; shift
	echo "$n=$($T $((20 * scale)) luna-send -n 1 "$@" </dev/null 2>&1 | tr -d '\n')"
}
one() { tr '\n' ' ' | sed 's/ *$//'; }
cmdline() { tr ' ' '\n' </proc/cmdline | sed -n "s/^$1=//p" | head -n 1; }

# apps call the public APIs as public clients: on the public hub where there are two (webOS 1
# and 2, ls-public.conf), whose methods may differ from the private one's (W15M's connection
# manager: getStatus on the public bus, getstatus on the private); one hub: luna-send
P=luna-send
[ -e /etc/luna-service2/ls-public.conf ] && P=luna-send-pub
# pq NAME URL PAYLOAD: lq on the apps' bus; with two hubs also on the private one (NAME.prv):
# luna-send-pub is a public client without an app's permissions, which settingsservice and
# tvservice's public key table may refuse where the private hub answers
pq() {
	n=$1; shift
	echo "$n=$($T $((20 * scale)) $P -n 1 "$@" </dev/null 2>&1 | tr -d '\n')"
	[ "$P" = luna-send ] || lq "$n.prv" "$@"
}

# the system up: bootd's boot-done (a headless run starts at core-boot-done, before connman and
# others are), at most 150 s (stretched); the time it took is a fact
# (bootd's subscription tells of the change, wait-line.sh's luna_wait; a subscription that fails is
# asked for again a second later)
boot_done() {
	t0=$(cs)
	end=$((t0 + 15000 * scale))
	while [ "$(cs)" -lt $end ]; do
		if luna_wait $(((end - $(cs)) / 100 + 1)) 2 '"boot-done": *true' luna://com.webos.bootManager/getBootStatus; then
			echo "bootdone_wait=$(since "$t0")"
			return 0
		fi
		sleep 1
	done
	echo "bootdone_wait=none"
}

luna_info() {
	boot_done
	for w in modelName serialNum ethaddr chip webos.serial webos.ethaddr; do
		echo "cmdline.$w=$(cmdline $w)"
	done
	echo "uname=$(uname -r)"
	echo "bus=$P"
	echo "starfish_release=$(head -n 1 /etc/starfish-release 2>/dev/null)"
	# a global firmware's broadcast line is the board's: nyx-option-gen's (webOS 6)
	n=/tmp/var/run/tvconfig/nyx/tv.nyx.json
	[ -f $n ] && echo "nyx_system=$(sed -n 's/.*"tvBroadcastSystem": *"\([A-Z]*\)".*/\1/p' $n)"
	# the SoC name the firmware's hw-option-gen gives configd (K8LPN2 on chip=K8LPNN), which webOS 5+
	# builds boardType from
	h=/tmp/var/run/tvconfig/hwoption/tv.hw.json
	[ -f $h ] && echo "soc_chip=$(sed -n 's/.*"SoCChipType": *"\([A-Za-z0-9_]*\)".*/\1/p' $h)"
	# the OTA id the firmware's own files carry, which tvservice's otaId and nyx's hardware_id answer
	# (never the firmware collection's name, which may be another build's: W22O's AFABATPU). The newest
	# format first: etc/starfish/model_id.json (otaid; W20H on), etc/starfish/model_id (W16R to W19P),
	# and where there is neither (W15M, WT1H) the model pak's RELEASE.cfg (szOtaid) that
	# DILE_BOARDINFO_GetOTAID reads; later releases keep a stale RELEASE.cfg (W16R's says W15U), so it
	# never comes first
	if [ -f /etc/starfish/model_id.json ]; then
		echo "ota_id=$(sed -n 's/.*"otaid": *"\([A-Za-z0-9_]*\)".*/\1/p' /etc/starfish/model_id.json)"
	elif [ -f /etc/starfish/model_id ]; then
		echo "ota_id=$(head -n 1 /etc/starfish/model_id)"
	elif [ -f /mnt/lg/model/RELEASE.cfg ]; then
		echo "ota_id=$(sed -n 's/^szOtaid,\([A-Za-z0-9_]*\).*/\1/p' /mnt/lg/model/RELEASE.cfg)"
	fi
	S=luna://com.webos.service.tv.systemproperty
	# TV Device Information: each documented key on its own, then all of them in one call
	for k in boardType firmwareVersion modelName sdkVersion UHD _3d; do
		pq "sysinfo.$k" $S/getSystemInfo "{\"keys\":[\"$k\"]}"
	done
	# tvservice's own identity keys (sdx, FirstUse and the settings app read them)
	for k in otaId hardwareVersion serialNumber tvSystemName contiLangCountry platformName; do
		lq "tvsp.getSystemInfo.$k" $S/getSystemInfo "{\"keys\":[\"$k\"]}"
	done
	lq tvsp.getCurrentCountryGroup $S/getCurrentCountryGroup '{}'
	# Settings Service: each documented key of each category, and localeInfo
	G=luna://com.webos.settingsservice/getSystemSettings
	for k in country smartServiceCountryCode2 audioGuidance; do
		pq "settings.option.$k" $G "{\"category\":\"option\",\"keys\":[\"$k\"]}"
	done
	for k in captionEnable captionAnalog captionDigital captionStyle captionSize captionFont \
		captionTextColor captionTextOpacity captionBgColor captionBgOpacity captionEdgeType \
		captionEdgeColor captionWindowColor captionWindowOpacity; do
		pq "settings.caption.$k" $G "{\"category\":\"caption\",\"keys\":[\"$k\"]}"
	done
	pq settings.localeInfo $G '{"keys":["localeInfo"]}'
	# Connection Manager, both names
	pq connman.palm luna://com.palm.connectionmanager/getStatus '{}'
	pq connman.webos luna://com.webos.service.connectionmanager/getStatus '{}'
	# Device Unique ID
	pq sm.getIDs luna://com.webos.service.sm/deviceid/getIDs '{"idType":["LGUDID"]}'
	# System Service, Application Manager, Magic Remote, Camera, BLE GATT: their read-only getters
	pq systime luna://com.palm.systemservice/time/getSystemTime '{}'
	pq sam.getAppLoadStatus luna://com.webos.applicationManager/getAppLoadStatus '{"appId":"com.webos.app.livetv"}'
	pq mrcu.getAPIVersion luna://com.webos.service.mrcu/getAPIVersion '{}'
	pq mrcu.getSensorState luna://com.webos.service.mrcu/sensor2/getSensorState '{}'
	pq camera.getList luna://com.webos.service.camera/getList '{}'
	pq blegatt.getState luna://com.webos.service.blegatt/getState '{}'
	# nyx: every key its help lists, each queried on its own; a nyx-cmd whose help lists none
	# (webOS 26's, options only: -f, --query, --item) names its keys in its query of them all
	for d in OSInfo DeviceInfo; do
		keys=$(nyx-cmd -h $d 2>&1 | sed -n '/^QUERY *$/,$p' | sed -n 's/^  \([a-z_0-9]*\)  .*/\1/p')
		[ -n "$keys" ] || keys=$($T $((10 * scale)) nyx-cmd $d --query -f json </dev/null 2>/dev/null |
			sed -n 's/^ *"\([a-z_0-9]*\)": .*/\1/p')
		echo "nyx.$d.keys=$(echo $keys)"
		for k in $keys; do
			# stdout (the value: its first line; .more the rest) and stderr (.err) apart
			v=$($T $((10 * scale)) nyx-cmd $d query $k </dev/null 2>/tmp/tv-nyx.err); rc=$?
			echo "nyx.$d.$k=rc=$rc $(printf '%s\n' "$v" | head -n 1)"
			m=$(printf '%s\n' "$v" | sed 1d | one)
			[ -n "$m" ] && echo "nyx.$d.$k.more=$m"
			e=$(one </tmp/tv-nyx.err)
			[ -n "$e" ] && echo "nyx.$d.$k.err=$e"
		done
	done
	rm -f /tmp/tv-nyx.err
	echo "TV FACTS END"
}

network() {
	url=$1 name=$2
	echo "addr=$( (ip -4 addr show eth0 || ifconfig eth0) 2>&1 | one)"
	echo "route=$(cat /proc/net/route | one)"
	for f in /etc/resolv.conf /var/run/resolv.conf /tmp/resolv.conf; do
		[ -e $f ] && echo "resolv=$f $(grep -v '^#' $f | one)"
	done
	# the connection manager under each name and spelling it has had (webOS 1 and 2: com.palm's
	# getstatus)
	lq connman.webos.getStatus luna://com.webos.service.connectionmanager/getStatus '{}'
	lq connman.palm.getStatus luna://com.palm.connectionmanager/getStatus '{}'
	lq connman.palm.getstatus luna://com.palm.connectionmanager/getstatus '{}'
	# the guest's resolver (connman's proxy on the loopback, resolv.conf's), with busybox's
	# nslookup, which every firmware has (its reverse lookups take up to 20 s; getent is not on
	# webOS 1 to 3.4, and W17H's glibc 2.19 answers `getent ahosts` with nothing where wget and
	# curl resolve)
	v=$($T $((60 * scale)) nslookup "$name" </dev/null 2>&1); rc=$?
	echo "dns=nslookup rc=$rc $(printf %s "$v" | one)"
	v=$($T $((20 * scale)) wget -q -O - "$url" </dev/null 2>&1); rc=$?
	echo "http=rc=$rc $(printf %s "$v" | one)"
	echo "TV FACTS END"
}

SAM=luna://com.webos.applicationManager
# app_state LANE: the facts every app step ends with (headless: no compositor to ask; the
# stand-in does not answer)
app_state() {
	lq sam_fg $SAM/getForegroundAppInfo '{}'
	if [ "$1" != headless ]; then
		lq lsm_fg luna://com.webos.surfacemanager/getForegroundAppInfo '{}'
		lq lsm_state luna://com.webos.surfacemanager/getCurrentState '{}'
	fi
	lq running $SAM/running '{}'
	# WebAppMgr: its browser process (the one without Chromium's --type=; its renderers, zygote and
	# short-lived utility processes carry the same name), and every one's parent and command line
	wam=
	for p in $(pidof WebAppMgr); do
		c=$(tr '\0' ' ' </proc/$p/cmdline 2>/dev/null)
		case $c in *--type=*) ;; *) wam="$wam${wam:+ }$p" ;; esac
		echo "proc.wam.$p=ppid $(sed -n 's/^PPid:[[:space:]]*//p' /proc/$p/status 2>/dev/null) $(printf %s "$c" | cut -c1-200)"
	done
	echo "pid.wam=$wam"
	# the compositor (webOS 1's runs under another name than its binary's: pidof misses it)
	lsm=
	for p in /proc/[0-9]*; do
		c=$(tr '\0' ' ' <$p/cmdline 2>/dev/null) || continue
		case $c in
		*/surface-manager*|surface-manager*) lsm="$lsm${lsm:+ }${p#/proc/}" ;;
		esac
	done 2>/dev/null
	echo "pid.lsm=$lsm"
	# crash reports so far (crashd's librdx: RDXDErr3_<process>__Linux Crash ...), and what the
	# test app logged to the console
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	# and each one's signature: "crashsig.<pid>=<process> <signal> <frame>...", the frames
	# (symbol+offset) of its first backtrace, the crashing thread's, for tvsuite's EXPECTED_CRASHES
	for f in /var/log/reports/librdx/RDXDErr*.gz; do
		[ -f "$f" ] || continue
		id=$(basename "$f" | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\2 \1/p')
		[ -n "$id" ] || continue
		echo "crashsig.${id%% *}=${id#* } $(gzip -dc "$f" 2>/dev/null | awk '
			/^Signal:/ && s == "" { s = $2 }
			/^Backtrace: tid/ { n++ }
			n == 1 && /\(.*\)/ && k++ < 32 { sub(/^[^(]*\(/, ""); sub(/\).*/, ""); fr = fr " " $0 }
			END { print s fr }')"
	done
	echo "console=$(grep -h TVSUITE /var/log/messages 2>/dev/null | tail -n 2 | tr '\n' ' ' | cut -c1-400)"
	echo "uptime=$(cut -d' ' -f1 /proc/uptime)"
	echo "TV FACTS END"
}
# in_front ID LANE: graphics, sam's foreground app or a compositor window of ID's (overlays such
# as Home are the compositor's only); headless (no compositor), in sam's running list
in_front() {
	if [ "$2" = headless ]; then
		$T $((10 * scale)) luna-send -n 1 $SAM/running '{}' </dev/null 2>/dev/null | grep -q "\"id\": *\"$1\""
		return
	fi
	$T $((10 * scale)) luna-send -n 1 $SAM/getForegroundAppInfo '{}' </dev/null 2>/dev/null |
		grep -q "\"appId\": *\"$1\"" && return 0
	$T $((10 * scale)) luna-send -n 1 luna://com.webos.surfacemanager/getForegroundAppInfo '{}' </dev/null 2>/dev/null |
		grep -q "\"$1\""
}
close_alerts() {
	for a in $( (zcat /var/log/messages.*.gz 2>/dev/null; cat /var/log/messages) |
			grep '"alertAction":"open"' | grep -o '"alertId":"[^"]*"' | cut -d'"' -f4 | sort -u); do
		r=$($T $((10 * scale)) luna-send -n 1 luna://com.webos.notification/closeAlert "{\"alertId\":\"$a\"}" </dev/null 2>&1 | tr -d ' \n')
		echo "alert_closed=$a $r"
	done
	# an alert whose id PmLog does not have (webOS 23 Home's EU energy-saving notice: notificationmgr
	# logs no alertId) cannot be closed by id: wait for it to go (that one times out after 120 s), as
	# surface-manager's last visibility line for the alert window says (getCurrentState says
	# alertView only once an app is in front of Home). The wait ends when the alert has gone; its cap,
	# 150 s, is the firmware's 120 s timeout and 30 s more.
	i=0
	while alert_shown; do
		[ $i -ge $((150 * scale)) ] && break
		sleep 2; i=$((i + 2))
	done
	[ $i -eq 0 ] || echo "alert_wait=$i"
}
alert_shown() {
	(zcat /var/log/messages.*.gz 2>/dev/null; cat /var/log/messages) |
		grep '"app_id":"com.webos.app.alert","visible":' | sort | tail -n 1 | grep -q '"visible":true'
}
app_launch() {
	id=$1 params=${2:-\{\}} lane=$3 limit=$4 also=$5
	# installed and visible to sam (a firmware's pak may hold an app its region or model filters
	# out): getAppInfo first; an app sam does not know is not launched
	info=$($T $((20 * scale)) luna-send -n 1 $SAM/getAppInfo "{\"id\":\"$id\"}" </dev/null 2>&1 | tr -d '\n')
	echo "appinfo=$info"
	if ! echo "$info" | grep -q '"returnValue": *true'; then
		echo "present=no"
		app_state "$lane"
		return
	fi
	echo "present=yes"
	# a system alert left open (W22O queue's first boot: surfacemanager's "Parental Controls have
	# been reset", waiting for OK) covers the app the steps capture: closed first, as a viewer would,
	# by the ids PmLog has of the alerts opened (closeAllAlerts closes only the caller's own)
	[ "$lane" = headless ] || close_alerts
	# a web app's launch waits for WebAppMgr, which headless has not: a short wait there
	if [ "$lane" = headless ]; then
		echo "launch=$($T $((5 * scale)) luna-send -n 1 $SAM/launch "{\"id\":\"$id\",\"params\":$params}" </dev/null 2>&1 | tr -d '\n')"
	else
		lq launch $SAM/launch "{\"id\":\"$id\",\"params\":$params}"
	fi
	# ALSO: what sam may open in the app's place (LG's terms screen for an app whose terms the
	# set's user has not agreed to); front_id says which came up. sam's subscription (graphics:
	# its foreground app; headless: its running list) tells of the change; each of its answers,
	# and every second (a compositor's window sam does not have), a look as in_front's
	t0=$(cs)
	front_line() {
		for f in "$id" $also; do
			case $1 in
			@tick) in_front "$f" "$lane" ;;
			*) echo "$1" | grep -q "\"$([ "$lane" = headless ] && echo id || echo appId)\": *\"$f\"" ;;
			esac && { echo "$f" >/tmp/tv-front; return 0; }
		done
		return 1
	}
	rm -f /tmp/tv-front
	if in_front "$id" "$lane"; then front=$id
	elif [ -n "$also" ] && in_front "$also" "$lane"; then front=$also
	elif wait_line "$limit" 1 front_line luna-send -i \
		$SAM/$([ "$lane" = headless ] && echo running || echo getForegroundAppInfo) '{"subscribe":true}'; then
		front=$(cat /tmp/tv-front)
	else front=
	fi
	rm -f /tmp/tv-front
	[ -n "$front" ] && echo "front_wait=$(since "$t0")" || echo "front_wait=none"
	echo "front_id=$front"
	app_state "$lane"
}
# entry ID: sam's running list's entry for ID, on one line ("" when not running); id is not
# always its first key (W22H's sam puts webprocessid and defaultWindowType first)
entry() {
	$T $((10 * scale)) luna-send -n 1 $SAM/running '{}' </dev/null 2>/dev/null | tr -d ' \n' |
		grep -o "{[^{}]*\"id\":\"$1\"[^{}]*}"
}
# closed: gone from the running list, or another process of it (Live TV, the TV's base app, comes
# back when nothing else is in front)
app_close() {
	id=$1 limit=$2 lane=$3
	before=$(entry "$id")
	echo "close_before=$before"
	t0=$(cs)
	# sam's running list's subscription tells of the change (each answer a look at the entry), a
	# look every second too
	gone() { [ "$(entry "$id")" != "$before" ]; }
	lq close $SAM/closeByAppId "{\"id\":\"$id\"}"
	if [ -z "$before" ] || gone || wait_line "$limit" 1 gone luna-send -i $SAM/running '{"subscribe":true}'; then
		echo "gone_wait=$(since "$t0")"
	else
		echo "gone_wait=none"
	fi
	app_state "$lane"
}
# appinstalld's subscription (luna-send -i, as ares-install) until its answer matches $3, at most
# 120 s (stretched); its lines, on one. REGRESS_STREAM=1 (a `beanjar shell` session): the answers
# go out as they come too (tee writes each at once), the host settles the wait with a line on
# stdin once one matches (tests/regress/step.py --until), or ends stdin at its own limit
dev_call() {
	n=$1; shift
	o=/tmp/tv-dev.out
	if [ -n "$REGRESS_STREAM" ]; then
		t0=$(cut -d' ' -f1 /proc/uptime)
		{ luna-send -i "$1" "$2" </dev/null 2>&1 & echo $! >$o.pid; wait; } | tee $o &
		read -r _
		kill $(cat $o.pid) 2>/dev/null
		wait
		t1=$(cut -d' ' -f1 /proc/uptime)
		cs=$((${t1%.*}${t1#*.} - ${t0%.*}${t0#*.}))
		echo "$n=$(tr '\n' ' ' <$o)"
		echo "$n.wait=$((cs / 100)).$((cs % 100 / 10))"
		rm -f $o $o.pid
		return
	fi
	luna-send -i "$1" "$2" </dev/null >$o 2>&1 &
	p=$!
	i=0
	until grep -q -E "$3" $o || [ $i -ge $((120 * scale)) ]; do sleep 1; i=$((i + 1)); done
	kill $p 2>/dev/null
	echo "$n=$(tr '\n' ' ' <$o)"
	echo "$n.wait=$i"
	rm -f $o
}
app_install() {
	ipk=$1 id=$2
	d=/media/developer/temp
	mkdir -p $d && cp "$ipk" $d/tvsuite.ipk
	echo "devmode_enabled=$([ -e /var/luna/preferences/devmode_enabled ] && echo yes || echo no)"
	dev_call install luna://com.webos.appInstallService/dev/install \
		"{\"id\":\"$id\",\"ipkUrl\":\"$d/tvsuite.ipk\",\"subscribe\":true}" \
		'"state": *"(installed|install failed)"|"returnValue": *false'
	rm -f $d/tvsuite.ipk
	# appinstalld's "installed" comes before sam has registered the app: wait for sam to know it
	# (its app list's subscription, and a getAppInfo each second for a release whose list sends
	# no change), at most 10 s (stretched); known at once, no wait
	app_known() { $T 5 luna-send -n 1 $SAM/getAppInfo "{\"id\":\"$id\"}" </dev/null 2>&1 | grep -q '"returnValue": *true'; }
	app_listed() {
		if [ "$1" = @tick ]; then app_known; else echo "$1" | grep -q "\"id\": *\"$id\""; fi
	}
	if ! app_known; then
		t0=$(cut -d' ' -f1 /proc/uptime)
		wait_line $((10 * scale)) 1 app_listed luna-send -i $SAM/listApps '{"subscribe":true}' || echo "app_listed=never"
		t1=$(cut -d' ' -f1 /proc/uptime)
		cs=$((${t1%.*}${t1#*.} - ${t0%.*}${t0#*.}))
		echo "appinfo.wait=$((cs / 100)).$((cs % 100 / 10))"
	fi
	lq appinfo $SAM/getAppInfo "{\"id\":\"$id\"}"
	echo "TV FACTS END"
}

tee_step() {
	lib=$1 sstore=$2
	shift 2
	probe=/mnt/host/build/tests/regress/tee/tee-probe
	if [ -c /dev/tee0 ]; then echo "tee_dev=char"; else echo "tee_dev=$(ls -l /dev/tee0 2>&1 | cut -c1-60)"; fi
	$T $((60 * scale)) $probe "$lib" open "$sstore" "$@" 2>&1
	echo "probe_open_rc=$?"
	$T $((120 * scale)) $probe "$lib" sstore "$sstore" 2>&1
	echo "probe_sstore_rc=$?"
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	t=
	for f in /var/log/reports/librdx/*.gz; do
		[ -f "$f" ] || continue
		gzip -dc "$f" 2>/dev/null | grep -q 'TEEC_\|SStore\|sstore' &&
			t="$t${t:+ }$(basename "$f" | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p')"
	done
	echo "tee_crashes=$t"
	echo "TV FACTS END"
}

histogram() {
	suite=$1
	probe=/mnt/host/build/tests/regress/histogram/hist-probe.so
	dev=/var/luna/preferences/vt_devmode
	echo "crashes_before=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	made=
	if [ -e $dev ]; then echo "vt_devmode=existed"; else touch $dev && made=1; echo "vt_devmode=${made:+made}"; fi
	o=/tmp/tvsuite-histogram.$$
	HIST_PROBE=1 HIST_WAIT_MS=$((2000 * scale)) LD_PRELOAD=$probe $T $((60 * scale)) "$suite" </dev/null >$o 2>&1
	echo "probe_rc=$?"
	grep -E '^hist\.|LSRegister|rror|denied|refused' $o | cut -c1-20000
	rm -f $o
	[ -z "$made" ] || rm -f $dev
	echo "vt_devmode_after=$([ -e $dev ] && echo yes || echo no)"
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	echo "TV FACTS END"
}

crash_list() {
	ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' '
}
cs() { cut -d' ' -f1 /proc/uptime | tr -d .; } # uptime in centiseconds

# the screenshot API's one-shot (SVC: tvservice's tv.capture or captureservice) of the composed
# screen into /tmp, then copied to the share's regress/capture/screen.FORMAT for the host to judge
capture_screen() {
	svc=$1 method=$2 fmt=$3 w=$4 h=$5
	ext=$(echo "$fmt" | tr 'A-Z' 'a-z')
	f=/tmp/tvsuite-capture.$$.$ext d=/mnt/host/out/regress/capture
	mkdir -p $d && rm -f $d/screen.*
	echo "crashes_before=$(crash_list)"
	t0=$(cs)
	o=$($T $((30 * scale)) luna-send -n 1 luna://$svc/executeOneShot \
		"{\"path\":\"$f\",\"method\":\"$method\",\"format\":\"$fmt\",\"width\":$w,\"height\":$h}" </dev/null 2>&1)
	echo "luna_rc=$?"
	echo "took_ms=$((($(cs) - t0) * 10))"
	echo "answer=$(echo "$o" | tr -d '\n' | cut -c1-600)"
	echo "file_bytes=$(wc -c <$f 2>/dev/null)"
	cp $f $d/screen.$ext 2>/dev/null && echo "copied=screen.$ext"
	rm -f $f
	echo "crashes=$(crash_list)"
	echo "TV FACTS END"
}

# libvtcapture's frame calls through tests/regress/capture/vt-probe.so preloaded into SUITE (the
# firmware's vtCaptureTestSuite, which has the library's luna role from 1.0.0-56 on; before, into
# luna-send, whose role allows any name): one W x H frame (location
# DUMP, default the probe's: blended where the library can select it), its planes copied to the
# share's regress/capture/NAME (default vt.yuv). TRIES (default 1): runs until one gives a frame,
# 2 s apart (the video location has none until the shown video window's first picture)
capture_vt() {
	suite=$1 w=$2 h=$3 dump=$4 name=${5:-vt.yuv} tries=${6:-1}
	probe=/mnt/host/build/tests/regress/capture/vt-probe.so
	f=/tmp/tvsuite-vt.$$.yuv d=/mnt/host/out/regress/capture o=/tmp/tvsuite-vt.$$
	mkdir -p $d && rm -f $d/$name
	echo "crashes_before=$(crash_list)"
	if [ ! -x "$suite" ]; then
		echo "suite=absent"
		echo "crashes=$(crash_list)"
		echo "TV FACTS END"
		return
	fi
	# the suite where a luna role names it (1.0.0-56 on), else luna-send, whose privileged role
	# allows any name: the library's resource manager client registers com.webos.rm.client.*
	run=$suite host=
	if ! grep -qs "\"$suite\"" /usr/share/luna-service2/roles.d/*.json; then
		run=/usr/bin/luna-send host=/usr/bin/luna-send
	fi
	echo "host=$run"
	i=0
	while :; do
		i=$((i + 1))
		# env, not leading assignments: an assignment that comes out of an expansion is a command word
		env VT_PROBE=1 VT_WIDTH=$w VT_HEIGHT=$h VT_OUT=$f ${dump:+VT_DUMP=$dump} ${host:+VT_HOST=$host} \
			LD_PRELOAD=$probe "$run" </dev/null >$o 2>&1 &
		p=$! k=0
		while kill -0 $p 2>/dev/null && [ $k -lt $((60 * scale)) ]; do sleep 1; k=$((k + 1)); done
		if kill -0 $p 2>/dev/null; then
			# where a hung probe waits: each thread's name, kernel wait channel and system call
			for t in /proc/$p/task/*; do
				echo "hung.${t##*/}=$(cat $t/comm 2>/dev/null) wchan=$(cat $t/wchan 2>/dev/null) syscall=$(cat $t/syscall 2>/dev/null | cut -d' ' -f1-4)"
			done
			ls -l /proc/$p/fd 2>/dev/null | sed -n 's/.* \([0-9]*\) -> \(.*\)$/hung.fd.\1=\2/p' | grep -v 'pipe:\|socket:\|/dev/null' | head -n 20
			kill $p; sleep 1; kill -9 $p 2>/dev/null
			wait $p 2>/dev/null
			rc=124
		else
			wait $p
			rc=$?
		fi
		grep -q '^vt\.frame=' $o && break
		[ $i -ge $tries ] && break
		sleep 2
	done
	echo "tries=$i"
	echo "probe_rc=$rc"
	grep -E '^vt\.' $o | cut -c1-400
	echo "error=$(grep -E 'LSRegister|rror|denied|refused|ailed' $o | head -n 3 | tr '\n' ' ' | cut -c1-300)"
	cp $f $d/$name 2>/dev/null && echo "copied=$name"
	rm -f $f $o
	echo "crashes=$(crash_list)"
	echo "TV FACTS END"
}

gles() {
	echo "cap=$(grep -v '^#' /usr/share/beanjar/gles-version 2>/dev/null | grep . | head -n 1)"
	o=$($T $((60 * scale)) /mnt/host/build/tests/gl/gles-version 2>&1)
	echo "probe_rc=$?"
	echo "$o" | cut -c1-20000
	echo "TV FACTS END"
}

# dout_fact NAME: the digital output's mode where a Realtek audio CPU stand-in keeps it
# (/proc/rtk/dout: format nonpcm channels pcm_port changes stream_channels), as dout.NAME=...;
# nothing elsewhere
dout_fact() {
	[ -r /proc/rtk/dout ] && echo "dout.$1=$(tr '\n' ' ' </proc/rtk/dout)"
}

# dout_events SINCE: what that stand-in noted after SINCE (its log's own time) in /proc/rtk/writes,
# which the stockaudio layer turns on: the digital output's modes and sessions in order, as
# dout.ev=TIME TEXT
dout_events() {
	[ -r /proc/rtk/writes ] || return 0
	awk -v t="$1" '$2 == "ao" && $1 + 0 > t + 0 && /DPHY|channel [0-9]+/ && match($0, / [0-9]+: /) {
		print "dout.ev=" $1 " " substr($0, RSTART + RLENGTH) }' /proc/rtk/writes
}

# the audio step: the Audio API's own calls as an app makes them (the public hub where there are
# two), one tone per phase through PulseAudio (paplay, a native client's path), a pause after each
# so the host's recording keeps the phases apart; read-back with getVolume after every change
ap() {
	n=$1; shift
	echo "$n=$($T $((20 * scale)) $P -n 1 "$@" </dev/null 2>&1 | tr -d '\n')"
}
audio_step() {
	d=$1 svc=$2 k=$3 rb=${4:-$2/getVolume} hw=$5
	# the read-back (the expected table's audio readback): webOS 5 on, audiod's master/getVolume for
	# the active sound output, as the Settings app asks it (soundOutput given)
	rbp='{}'
	case $rb in */master/*)
		so=$($T $((20 * scale)) luna-send -n 1 luna://com.webos.service.audio/getSoundOutput '{}' </dev/null 2>&1 |
			sed -n 's/.*"soundOutput":"\([^"]*\)".*/\1/p')
		echo "sound_output=$so"
		rbp="{\"soundOutput\":\"$so\"}" ;;
	esac
	dout_fact before
	echo "pulse=$(pidof pulseaudio)"
	echo "sinks=$(pactl list short sinks 2>&1 | awk '{print $2}' | tr '\n' ' ')"
	echo "default_sink=$(pactl info 2>&1 | sed -n 's/^Default Sink: //p')"
	# the TV's volume lgemu.ko reports while a tone plays (the line the players read from
	# sound-status; the card plays at full scale, the judge applies it as a player would)
	sound() { echo "sound.$1=$(dd if=/dev/lgemu-sound bs=128 count=1 2>/dev/null | tr -d '\n')"; }
	# a second of silence before and after each tone: the gaps that part the tones in the host's
	# recording (not a wait on the guest)
	play() {
		sleep 1
		sound "$1"
		o=$($T $((30 * scale)) paplay "$d/$1.wav" 2>&1); r=$?
		echo "play.$1=$(echo "$o" | tr '\n' ' ')rc=$r"
		sleep 1
	}
	# a master volume change first (down and up: the same volume): until one, W18R's and W19P's
	# audiod gives the first app stream 90 % of pdefaultapp's volume (palm-policy's "requested
	# volume is 90"), every later one 100 %
	ap warm.down $svc/volumeDown '{}'
	ap warm.up $svc/volumeUp '{}'
	ap vol.native $rb "$rbp"
	play native
	# the same volume through ALSA, to pcm_output's own PCM, which PulseAudio holds until its
	# suspend-on-idle lets it go
	if [ -n "$hw" ] && [ "$hw" != - ]; then
		i=0
		until pactl list short sinks 2>/dev/null | grep -q "pcm_output.*SUSPENDED"; do
			[ $i -ge $((20 * scale)) ] && break
			sleep 1; i=$((i + 1))
		done
		echo "hw.suspend_wait=$i"
		sound hw
		o=$($T $((30 * scale)) aplay -q -D "$hw" "$d/hw.wav" 2>&1); r=$?
		echo "play.hw=$(echo "$o" | tr '\n' ' ')rc=$r"
		sleep 1
	fi
	i=0; while [ $i -lt $k ]; do ap down.$i $svc/volumeDown '{}'; i=$((i + 1)); done
	ap vol.down $rb "$rbp"
	play down
	ap mute $svc/setMuted '{"muted":true}'
	ap vol.muted $rb "$rbp"
	play muted
	# the set put back as it was (unmuted, k volumeUp) for the steps after this one, no tone
	ap unmute $svc/setMuted '{"muted":false}'
	i=0; while [ $i -lt $k ]; do ap up.$i $svc/volumeUp '{}'; i=$((i + 1)); done
	dout_fact after
	echo "TV FACTS END"
}

# web_log CASE: what the page logged of CASE's last run where its console reaches PmLog (the
# host has its beacons in any case), the media stack's error lines among the last 400 of messages
# (PmLog) and the sinks' among legacy-log's last 40 (their plain syslog), the crash reports
web_log() {
	c=$1
	awk -v k="TVSUITE web $c " 'index($0, k "start") { n = 0; split("", l) } index($0, k) { l[n++] = substr($0, index($0, k) + length(k)) }
		END { for (i = 0; i < n; i++) print "page=" l[i] }' /var/log/messages 2>/dev/null
	tail -n 400 /var/log/messages 2>/dev/null | grep -v TVSUITE |
		grep -E '[Ee]rror|ERROR|[Ff]ail|FAIL|not support|NOT_SUPPORT|vsm register' |
		grep -E 'media|pipeline|umediaserver|uMediaServer|gst|GST|vdec|adec|sink|omx|OMX|VDEC|lpbin|MediaPlayer|SourceBuffer' |
		tail -n 30 | cut -c1-300 | sed 's/^/media=/'
	tail -n 40 /var/log/legacy-log 2>/dev/null | grep -E 'vdecsink|adecsink|mediaport' | tail -n 8 | cut -c1-300 | sed 's/^/sink=/'
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	echo "TV FACTS END"
}

# log_all LOG: every rotated file of LOG (LOG.N or LOG.N.gz, the highest N the oldest), then LOG: the
# guest rotates /var/log/messages by size, every 5-25 s on a busy release, so a check's window can
# span several files (LOADCOMPLETED lost from its head otherwise)
log_all() {
	for f in $(ls "$1".* 2>/dev/null | sed -n 's/.*\.\([0-9][0-9]*\)\(\.gz\)\{0,1\}$/\1 &/p' | sort -rn | cut -d' ' -f2); do
		case $f in
		*.gz) zcat "$f" 2>/dev/null ;;
		*) cat "$f" 2>/dev/null ;;
		esac
	done
	cat "$1" 2>/dev/null
}
# smp_lines LOG: LOG's SMPCHECK lines, rotated files included
smp_lines() {
	log_all "$1" | grep 'SMPCHECK'
}
# the SMP check app (tests/regress/smp/smpcheck.c) logs every line with "SMPCHECK" through PmLog and syslog
# and ends with "SMPCHECK frames=..." (or "SMPCHECK no...": it could not run); PmLog's lines are in
# messages, but webOS 5's client whitelist drops them, and then legacy-log has them (syslog's)
# ndl_lines LOG TOKEN: LOG's NDLCHECK lines (as smp_lines) from the one of the run TOKEN on: the
# step launches the app once per API, and the earlier runs' lines are in the same log
ndl_lines() {
	log_all "$1" | grep 'NDLCHECK' | awk -v t="$2" 'index($0, t) { on = 1 } on'
}
# the direct media check app (tests/regress/ndl/ndlcheck.c) logs as smpcheck does, with "NDLCHECK",
# its first line the launch parameters, its last "NDLCHECK api=..." (or "NDLCHECK no ...": it could not run)
ndl() {
	id=$1 secs=$2 params=$3
	token=$(echo "$params" | sed -n 's/.*"run":"\([^"]*\)".*/\1/p')
	echo "crashes_before=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	# the digital output's mode, and its stand-in's log so far
	dout_fact start
	mark=$([ -r /proc/rtk/writes ] && tail -n 1 /proc/rtk/writes | cut -d' ' -f1)
	# the summary line as the logs get it (their tail, from before the launch), then which log has it
	t0=$(cs)
	ndl_end() { case $1 in *"NDLCHECK api="* | *"NDLCHECK no "*) return 0 ;; esac; return 1; }
	WL_START="lq launch $SAM/launch '{\"id\":\"$id\",\"params\":$params}'" \
		wait_line $((secs * scale)) 0 ndl_end tail -n 0 -F /var/log/messages /var/log/legacy-log
	unset WL_START
	echo "line_wait=$(since "$t0")"
	i=0 log=
	until [ -n "$log" ] || [ $i -ge $((secs * scale)) ]; do
		for f in /var/log/messages /var/log/legacy-log; do
			ndl_lines $f "$token" | grep -q -E 'NDLCHECK (api=|no )' && { log=$f; break; }
		done
		[ -n "$log" ] || { sleep 1; i=$((i + 1)); }
	done
	echo "wait=$i"
	dout_fact run
	dout_events "${mark:-0}"
	# without a summary, whichever log has the run's lines
	[ -n "$log" ] || for f in /var/log/messages /var/log/legacy-log; do
		ndl_lines $f "$token" | grep -q . && { log=$f; break; }
	done
	ndl_lines ${log:-/var/log/messages} "$token" | sed 's/^.* NDLCHECK \({} \)\{0,1\}//; s/^/ndl=/' | cut -c1-300 | tail -n 400
	# the media stack's error lines since the run's first (the APIs' own reasons are only in PmLog)
	awk -v t="$token" 'index($0, t) { on = 1 } on' /var/log/messages 2>/dev/null | grep -v NDLCHECK |
		grep -E '[Ee]rror|ERROR|[Ff]ail|FAIL|not support|NOT_SUPPORT|invalid' |
		grep -E 'NDL|ndl|DMPlayer|dmplayer|esplayer|lgnc|LGNC|smp|media|pipeline|ums|avc|gst|vdec|adec|sink|omx|OMX|DILE|HAL_' |
		tail -n 30 | cut -c1-300 | sed 's/^/media=/'
	# LG's Esplayer lines of the judge's MessageLooper-race signature (tvsuite.ndl_looper_race), from the
	# run's first line to its summary (the teardown after it runs the stuck looper's late jobs)
	awk -v t="$token" 'index($0, t) { on = 1 } on { print } on && /NDLCHECK (api=|no )/ { exit }' \
		/var/log/messages 2>/dev/null | grep -F -e 'first frame presented' -e 'send mediaVideoData' |
		tail -n 6 | cut -c1-300 | sed 's/^/lgesp=/'
	lq close $SAM/closeByAppId "{\"id\":\"$id\"}"
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	echo "TV FACTS END"
}

smp() {
	id=$1 secs=$2 params=$3
	# with parameters (a second run in one boot), this run's lines alone: from the one naming its token
	token=$(echo "$params" | sed -n 's/.*"run":"\([^"]*\)".*/\1/p')
	run_lines() { if [ "$token" ]; then smp_lines "$1" | awk -v t="$token" 'index($0, t) { on = 1 } on'; else smp_lines "$1"; fi; }
	echo "crashes_before=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	# the summary line as the logs get it (their tail, from before the launch), then which log has it
	t0=$(cs)
	smp_end() { case $1 in *"SMPCHECK frames="* | *"SMPCHECK no"*) return 0 ;; esac; return 1; }
	WL_START="lq launch $SAM/launch '{\"id\":\"$id\"${params:+,\"params\":$params}}'" \
		wait_line $((secs * scale)) 0 smp_end tail -n 0 -F /var/log/messages /var/log/legacy-log
	unset WL_START
	echo "line_wait=$(since "$t0")"
	i=0 log=
	until [ -n "$log" ] || [ $i -ge $((secs * scale)) ]; do
		for f in /var/log/messages /var/log/legacy-log; do
			run_lines $f | grep -q -E 'SMPCHECK (frames=|no)' && { log=$f; break; }
		done
		[ -n "$log" ] || { sleep 1; i=$((i + 1)); }
	done
	echo "wait=$i"
	# without a summary (the app died first), whichever log has its lines
	[ -n "$log" ] || for f in /var/log/messages /var/log/legacy-log; do
		run_lines $f | grep -q . && { log=$f; break; }
	done
	run_lines ${log:-/var/log/messages} | sed 's/^.* SMPCHECK \({} \)\{0,1\}//; s/^/smp=/' | cut -c1-300 | tail -n 400
	lq close $SAM/closeByAppId "{\"id\":\"$id\"}"
	echo "crashes=$(ls /var/log/reports/librdx 2>/dev/null | sed -n 's/^RDXDErr[0-9]*_\([^_]*\)__.*\.\([0-9][0-9]*\)\.[^.]*\.gz$/\1.\2/p' | tr '\n' ' ')"
	echo "TV FACTS END"
}

case $1 in
luna-info) luna_info ;;
network) network "$2" "$3" ;;
app-launch) app_launch "$2" "$3" "$4" "$5" "$6" ;;
app-state) app_state "$2" ;;
app-close) app_close "$2" "$3" "$4" ;;
app-install) app_install "$2" "$3" ;;
tee) shift; tee_step "$@" ;;
histogram) histogram "$2" ;;
capture-screen) capture_screen "$2" "$3" "$4" "$5" "$6" ;;
capture-vt) capture_vt "$2" "$3" "$4" "$5" "$6" "$7" ;;
gles) gles ;;
audio) audio_step "$2" "$3" "$4" "$5" "$6" ;;
unmute) ap unmute "$2/setMuted" '{"muted":false}'; ap down "$2/volumeDown" '{}'; ap up "$2/volumeUp" '{}'; echo "TV FACTS END" ;;
web-log) web_log "$2" ;;
smp) smp "$2" "$3" "$4" ;;
ndl) ndl "$2" "$3" "$4" ;;
acb)
	sh /mnt/host/tests/regress/video/acb-timeout.sh "$2"
	echo "acb_rc=$?"
	# the area's own lines (ACB's setCustomDisplayWindow reaching tv.display, the scaler's window)
	[ -n "$2" ] && tail -n +"$2" /var/log/messages | grep -a -E 'cal OSD|setForceWin|setCustomDisplayWindow|setDisplayWindow' | tail -n 12 | cut -c1-300 | sed 's/^/acbwin=/'
	echo "TV FACTS END"
	;;
*) echo "unknown step $1"; exit 1 ;;
esac
