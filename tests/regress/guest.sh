#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The regression runner's guest side (scripts/regress puts it into the VM's share with `host/scripts/vm-launcher
# put` and runs it in a session of the VM's shell channel, tests/regress/step.py). Runs in the initramfs:
#   sh /host/tests/regress/guest.sh boot SECONDS      wait for boot-done: "BOOTDONE <guest uptime>"
#                                                     (boot and ready add /proc/meminfo's totals)
#   sh /host/tests/regress/guest.sh ready SECONDS     headless: wait for core-boot-done from tvservice's
#                                                     tv-ready: "READY <guest uptime> <bootd's time
#                                                     of core-boot-done> <tvservice's pids>"
#                                                     (every RELEASE process, sorted, comma-joined;
#                                                     "none" in a firmware with no TV service),
#                                                     after "READY-ON <what it saw>": tv-ready,
#                                                     policy-close, tunerless or no-tv-service
#   sh /host/tests/regress/guest.sh tv-ready SECONDS  graphics, after boot-done: bootd's log has
#                                                     tvservice's tv-ready: "TVREADY <bootd's time>",
#                                                     or "TVREADY SKIP <why>" where none is sent
#   sh /host/tests/regress/guest.sh wam               graphics, after boot-done: WebAppMgr is on the bus
#                                                     (ls-monitor): "WAM PASS", "WAM SKIP <why>" where
#                                                     the firmware has none (or no ls-monitor), or
#                                                     "WAM FAIL <WAM_REASON>" and exit 1
#   sh /host/tests/regress/guest.sh fence             after a "WAM FAIL": the compositor's and
#                                                     WebAppMgr's blocked polls and the GPU fences
#                                                     (tests/regress/fence/fence-state.sh)
#   sh /host/tests/regress/guest.sh tvservice PIDS    tvservice (RELEASE) still processes PIDS (as
#                                                     ready printed them), answering
#   sh /host/tests/regress/guest.sh check-m1 LOGNAME [WAIT]  guest/scripts/check-m1.sh (WAIT for boot-done,
#                                                     default 10), its logs to out/logs/LOGNAME
#   sh /host/tests/regress/guest.sh app-calls [FW]    tests/regress/tvservice/app-calls.sh (put with this file), the firmware name
#   sh /host/tests/regress/guest.sh home-idle SECONDS wait until the compositor shows no Home
#                                                     launcher: "HOMEIDLE <guest uptime> <state>",
#                                                     or "HOMESHOWN ..." if it stays (webOS 4.5)
#   sh /host/tests/regress/guest.sh standby-prep      Quick Start+ on, out of factory state:
#                                                     "STANDBY READY <tvservice's pids, or - for
#                                                     none> <tvpowerd's pid>", or "STANDBY SKIP ..." where the
#                                                     firmware or the model has no Quick Start+
#   sh /host/tests/regress/guest.sh screensaver [S [GATE [SM [ACB]]]]  graphics, before the standby: two rounds
#                                                     of tvpower's turnOnScreenSaver, each until the
#                                                     power state subscription shows Screen Saver
#                                                     (tests/regress/luna-watch.sh: a short one
#                                                     shows too), 3 s for the firmware to end it,
#                                                     then turnOnScreen until Active:
#                                                     "SCREENSAVER N <s to Screen Saver> <s to Active>"
#                                                     a round, then "SCREENSAVER PASS"; "SCREENSAVER
#                                                     SKIP <why>" where tvpower has no such request,
#                                                     or GATE is 1 (tv-expect's screensaver gate)
#                                                     and tvpowerd's log shows Live TV's or acb's
#                                                     NACK and no Screen Saver, or SM is 1
#                                                     (tv-expect's screensaver screenmanager) and
#                                                     the firmware ends the saver while a window
#                                                     is unblocked and full screen, as its
#                                                     screenmanager does, or ACB is 1 (tv-expect's
#                                                     screensaver acb) and tvpowerd's TURNON_SENDER is
#                                                     com.webos.service.acb.client after AcbService's log
#                                                     of utp.broadcast's setPlayState playing; a
#                                                     state that stays (Screen Saver Ready, busy)
#                                                     past S s (default 60), or a Screen Saver the
#                                                     firmware otherwise ends first: "SCREENSAVER FAIL"
#   sh /host/tests/regress/guest.sh standby-watch SECS [prepare-suspend]  before the power-off: starts
#                                                     tests/regress/standby-watch.sh in webOS, in the
#                                                     background, for SECS s: the log lines that say why a
#                                                     power-off does not suspend, into
#                                                     /host/out/regress/standby-evidence.txt: "WATCHING"
#   sh /host/tests/regress/guest.sh reboot            sync, then the guest's restart (a power cycle that
#                                                     keeps the state), a second later, in the background
#   sh /host/tests/regress/guest.sh power-off         tvpower's powerOff (reason remoteKey), a
#                                                     second later, in the background (headless)
#   sh /host/tests/regress/guest.sh resumed PIDS PID [SECONDS]  after the wake: tvpowerd Active
#                                                     again (within SECONDS, default 30), tvpowerd
#                                                     (PID) unchanged, every tvservice in PIDS (- for
#                                                     none: always satisfied) still running:
#                                                     "RESUMED <s from the wake line to Active>"
#   sh /host/tests/regress/guest.sh luna-info         scripts/regress --tv: tests/regress/tv.sh luna-info
#                                                     (put with this file), its facts
#   sh /host/tests/regress/guest.sh network URL NAME  scripts/regress --tv: tests/regress/tv.sh network
#   sh /host/tests/regress/guest.sh app-* ARGS...     scripts/regress --tv's apps and draw steps:
#                                                     tests/regress/tv.sh app-* (launch, state,
#                                                     close, install)
#   sh /host/tests/regress/guest.sh tee LIB SSTORE TA...  scripts/regress --tv's tee step:
#                                                     tests/regress/tv.sh tee (with build/tests/regress/tee)
#   sh /host/tests/regress/guest.sh histogram SUITE  scripts/regress --tv's histogram step:
#                                                     tests/regress/tv.sh histogram (with build/tests/regress/histogram)
#   sh /host/tests/regress/guest.sh capture-screen SVC METHOD FORMAT W H  scripts/regress --tv's
#                                                     capture-screen step: tests/regress/tv.sh capture-screen
#   sh /host/tests/regress/guest.sh capture-vt SUITE W H [DUMP [NAME [TRIES]]]  scripts/regress --tv's capture-vt step:
#                                                     tests/regress/tv.sh capture-vt (with build/tests/regress/capture)
#   sh /host/tests/regress/guest.sh gles              scripts/regress --tv's gles step: tests/regress/tv.sh
#                                                     gles (with build/tests/gl/gles-version)
#   sh /host/tests/regress/guest.sh audio DIR SVC N RB HW  scripts/regress --tv's audio step:
#                                                     tests/regress/tv.sh audio (the host records)
#   sh /host/tests/regress/guest.sh unmute SVC     scripts/regress --tv's web step: tests/regress/tv.sh
#                                                     unmute (the Audio API's setMuted false)
#   sh /host/tests/regress/guest.sh web-log CASE   scripts/regress --tv's web step: tests/regress/tv.sh
#                                                     web-log (the page's and the media stack's lines)
#   sh /host/tests/regress/guest.sh smp ID SECONDS    scripts/regress --tv's smp step: tests/regress/tv.sh
#                                                     smp (the SMP check app's run and its lines)
#   sh /host/tests/regress/guest.sh ndl ID SECONDS PARAMS  scripts/regress --tv's ndl step: tests/regress/tv.sh
#                                                     ndl (the direct media check app's run and its lines)
#   sh /host/tests/regress/guest.sh acb [--mark|LINE]  tests/regress/tv.sh acb (the ndl step's area test)
#   sh /host/tests/regress/guest.sh bootd-ps          the process list (ps.txt's columns), for the bootd stall check
#   sh /host/tests/regress/guest.sh bootd-stall BOOTD ZOMBIE  bootd's thread signal masks, SIGCHLD
#                                                     to it and whether boot-done then comes
#                                                     (tests/regress/bootd-stall.sh, lib/bootdstall.py)
#   sh /host/tests/regress/guest.sh idle-cpu SECONDS WINDOWS  every process's and thread's CPU and
#                                                     context switches, WINDOWS+1 snapshots SECONDS
#                                                     apart (judged by tests/regress/lib/idlecpu.py)
#   sh /host/tests/regress/guest.sh idle-threads TIDS SAMPLES  threads TIDS (comma-joined):
#                                                     state, wchan, syscall, SAMPLES times
#   sh /host/tests/regress/guest.sh checklist [LASTINPUT [FILES [PICKS]]]  the bring-up checklist's
#                                                     facts, one "name=value" a line, judged on the host
#                                                     (tests/regress/lib/checklist.py); LASTINPUT: the
#                                                     EEPROM's Last_Input_info DB offset (0: none);
#                                                     FILES: the stock media plugin files, PICKS: the
#                                                     elements the players pick (KIND=ELEMENT), both
#                                                     comma-joined, - for none (tests/regress/lib/mediafiles.py)
# Each step's output goes to /host/out/regress/STEP.txt and its exit status to STEP.rc, written
# last: the host waits for STEP.rc (RUN_DIR/share/out/regress on the VM host). With REGRESS_STREAM=1
# (run in a `beanjar shell` session, tests/regress/step.py) both are the session's instead.
# TIME_SCALE (the environment, default 1; scripts/regress passes its qemu.TIME_SCALE, 4 under TCG)
# stretches every limit of the step's own (its luna-send timeouts and poll budgets) and goes on to
# check-m1.sh and app-calls.sh; the limits given as arguments come already stretched.
out=/host/out/regress
scale=${TIME_SCALE:-1}
step=$1
. "${0%/*}/lb-exit.sh"  # put with this file (the initramfs busybox has no dirname)
. "${0%/*}/idle-cpu.sh"  # the idle-cpu and idle-threads steps, put with this file too
# checklist's webOS half (checklist-webos, run through webos-enter, where /host is /mnt/host)
[ "$step" = checklist-webos ] || mkdir -p $out
# wt SECS PROG ARGS...: PROG inside webOS under the firmware's busybox timeout, which takes -t SECS
# before busybox 1.30 (webOS 6 and older) and a plain SECS from webOS 22 (busybox 1.31) on. The
# timeout stays inside webos-enter: nsenter -p forks, so one outside would orphan PROG. The
# syntax is found once webOS is up and kept in the initramfs's /run for the steps after.
wt() {
	f=/run/regress-timeout
	[ -s $f ] || { if webos-enter timeout -t 1 true </dev/null >/dev/null 2>&1; then echo "timeout -t" > $f
		elif webos-enter timeout 1 true </dev/null >/dev/null 2>&1; then echo timeout > $f
		else return 1; fi; }
	webos-enter $(cat $f) "$@"
}
up() { cut -d' ' -f1 /proc/uptime; }
# the guest's RAM at that point, after the step's mark line
mem() { grep -E '^(MemTotal|MemFree|MemAvailable|Cached|SwapTotal):' /proc/meminfo; }
boot() { # with the normal layer (LAYERS=normal,...) bootd ends at boot-done, its FirstUse completed
	# by the layer on a new state; FirstUse without it never sends boot-done
	# bootd's subscription tells of boot-done as it comes (tests/regress/wait-line.sh's luna_wait, in
	# webOS); before webOS's hub answers (the subscription fails), again a second later
	end=$(($(up | cut -d. -f1) + $1))
	while [ "$(up | cut -d. -f1)" -lt $end ]; do
		if webos-enter sh /mnt/host/tests/regress/wait-line.sh luna $((end - $(up | cut -d. -f1) + 1)) 2 \
			'"boot-done": *true' luna://com.webos.bootManager/getBootStatus </dev/null >/dev/null 2>&1; then
			echo "BOOTDONE $(up)"; mem; return 0
		fi
		sleep 1
	done
	s=$(wt $((10 * scale)) luna-send -n 1 luna://com.webos.bootManager/getBootStatus '{}' </dev/null 2>/dev/null)
	echo "no boot-done within $1 s; last status: $s"
	return 1
}
# Graphics, after boot-done (scripts/regress's boot step): bootd's boot-done can come by its timeout with
# WebAppMgr hung behind a compositor that waits on a lost GPU fence, so check that the firmware's
# WebAppMgr (if it has one) registered com.palm.webappmanager. A few looks a second apart: it registers
# before the first app can launch, so a late one is only a slow set.
wam() {
	have=
	for wf in /usr/sbin/WebAppMgr /usr/bin/WebAppMgr /sbin/WebAppMgr /bin/WebAppMgr; do
		in_webos "test -x $wf" && { have=$wf; break; }
	done
	[ -n "$have" ] || { echo "WAM SKIP the firmware has no WebAppMgr"; return 0; }
	in_webos "command -v ls-monitor" >/dev/null || { echo "WAM SKIP no ls-monitor to ask the bus"; return 0; }
	for i in 1 2 3; do
		in_webos "ls-monitor -l | grep -q com.palm.webappmanager" && { echo "WAM PASS $have"; return 0; }
		sleep 1
	done
	echo "WAM FAIL WebAppMgr not on the bus at boot-done (processes: $(in_webos 'pidof WebAppMgr' || echo none))"
	return 1
}
# Headless (scripts/regress --headless): Normal's boot-done comes only after the first app (the
# headless Live TV stand-in, which sends banner-ready at its launch) and the CPU-idle check. So
# headless waits for the first boot signal instead, core-boot-done, and requires that
# tvservice's tv-ready made it rather than bootd's timeout (30 s on webOS 1 and 2, 60 s on 3 and 4):
# bootd logs the Luna generateSignal in /var/log/bootd.log ("service_generateSignal=Payload(
# {"name":"tv-ready"})" on webOS 1 and 2, "Handle-generateSignal/Request({"name":"tv-ready"})" on 3
# and 4). core-boot-done without it fails at once. boot-done itself is check-m1's to wait for.
# webOS 5 (W20L) has no tvservice: its TV service is legacy-broadcast, and its bootd sends
# core-boot-done without waiting for tv-ready (the first app's utp.boot answer, 3 s in, before
# legacy-broadcast's tv-ready at 7 s on KVM); there ready waits for the tv-ready line itself.
# Or for servicemanager's lifecycle policy closing legacy-broadcast (lb-exit.sh's lb_policy_closed):
# with no channels and none of its tuner apps running, the stock policy closes it from rest-boot-done
# on, each time it comes back, and an instance closed before the end of its init sends no tv-ready.
# A set (and KVM) usually finishes one instance in time; a slow guest (TCG) may never do, so the close
# is stock readiness too (docs/research/spacebuns-fresh-state-restarts.md), once no instance has sent
# tv-ready for LB_CLOSE_GRACE s (scaled) after the first close.
LB_CLOSE_GRACE=20
# In FirstUse stock bootd waits only 15 s for tv-ready (lb-exit.sh's late_tv_ready), so tvservice's
# tv-ready may follow core-boot-done by its own timeout: ready waits this long (scaled) for it.
LATE_TV_READY_GRACE=30
in_webos() { wt $((10 * scale)) sh -c "$1" </dev/null 2>/dev/null; }
# every tvservice (RELEASE, webOS 5's legacy-broadcast) process as one token, sorted and
# comma-joined, so the sets compare (sorted in webOS: the initramfs's busybox has no sort)
# (webOS 6's is one of legacy-broadcast-atsc, -dvb, -arib, which legacy-broadcast.sh runs)
LB="legacy-broadcast legacy-broadcast-atsc legacy-broadcast-dvb legacy-broadcast-arib"
release_pids() { in_webos "pidof RELEASE $LB | tr ' ' '\n' | grep . | sort -n" | tr '\n' ',' | sed 's/,$//'; }
# webOS 5 and 6: no tvservice pak, legacy-broadcast in the rootfs (webOS 6: its script)
webos5() { in_webos "test -x /usr/sbin/legacy-broadcast || test -x /etc/systemd/system/scripts/legacy-broadcast.sh"; }
# no TV service at all: neither a tvservice pak nor legacy-broadcast (N21D, the tunerless webOS 24
# StanbyME: tv.systemproperty is tvservicemock, and nothing sends tv-ready, which its bootd does
# not wait for). There core-boot-done is the readiness, and tvservice's check is tvservicemock's answer.
no_tv() { ! webos5 && ! in_webos "ls /mnt/tvservice 2>/dev/null | grep -q ."; }
# a tunerless set's legacy-broadcast (N21D's webOS 6 StanbyME, an NMRM set: tv.hw.supportNMRM, from
# modelopt= digit 8, makes API_FE_IsTunerLessModel true): MAIN_FE_PreInitTask logs this and returns
# before tv_sysonoff_postFeInit, the only post of the condition tStartTune waits on without a
# timeout, so tStartTune and then tPostDbInit's LastInput LS2 init block and legacy-broadcast never
# sends tv-ready, as on the set. Its bootd boots on core-boot-done.
fe_tunerless() { in_webos "grep -q 'PreInitTask. Do Not Create task because it.s tunerless model' /var/log/legacy-broadcast-booting.log"; }
ready() {
	end=$(($(up | cut -d. -f1) + $1))
	while [ "$(up | cut -d. -f1)" -lt $end ]; do
		s=$(wt $((10 * scale)) luna-send -n 1 luna://com.webos.bootManager/getBootStatus '{}' </dev/null 2>/dev/null)
		case $s in *'"core-boot-done":true'*)
			t=$(up)
			# bootd writes the signal's line before it sends core-boot-done; allow for buffering
			i=0; while [ $i -lt $((3 * scale)) ]; do i=$((i + 1))
				log=$(in_webos "grep -E 'generateSignal.*\"name\":\"tv-ready\"|SIGNAL_core-boot-done' /var/log/bootd.log")
				case $log in *tv-ready*) break ;; esac
				sleep 1
			done
			core=$(printf '%s\n' "$log" | sed -n 's/^[A-Z]*( *\([0-9.]*\)).*SIGNAL_core-boot-done.*/\1/p' | head -n 1)
			case $log in *tv-ready*)
				echo "READY-ON tv-ready"
				echo "READY $t ${core:-?} $(release_pids)"; mem; return 0 ;;
			esac
			if webos5; then         # tv-ready comes after core-boot-done: wait for it
				closed=
				while [ "$(up | cut -d. -f1)" -lt $end ]; do
					log=$(in_webos "grep -E 'generateSignal.*\"name\":\"tv-ready\"' /var/log/bootd.log")
					case $log in *tv-ready*)
						tv=$(printf '%s\n' "$log" | sed -n 's/^[A-Z]*( *\([0-9.]*\)).*/\1/p' | head -n 1)
						echo "READY-ON tv-ready"
						echo "READY $(up) ${tv:-?} $(release_pids)"; mem; return 0 ;;
					esac
					# closed by the policy: a later instance may still send tv-ready (KVM: 0.5 s after
					# it starts), so give it LB_CLOSE_GRACE s before taking the close
					if [ -z "$closed" ] && closed=$(in_webos 'for f in /var/log/messages*; do case $f in *.gz) zcat $f ;; *) cat $f ;; esac; done | grep SERVICE_MANAGER_CLOSE' | lb_policy_closed); then
						grace=$(($(up | cut -d. -f1) + LB_CLOSE_GRACE * scale))
					fi
					if [ -n "$closed" ] && { [ "$(up | cut -d. -f1)" -ge "$grace" ] || [ "$(up | cut -d. -f1)" -ge $((end - 2)) ]; }; then
						echo "legacy-broadcast closed by servicemanager's lifecycle policy (priority_lowest: no channels, no tuner app) at $closed s, and no tv-ready $LB_CLOSE_GRACE s (x$scale) later; ready at core-boot-done"
						echo "READY-ON policy-close"
						echo "READY $t ${core:-?} $(release_pids)"; mem; return 0
					fi
					if fe_tunerless; then
						echo "tunerless: legacy-broadcast's front end did not start (its booting log), so it sends no tv-ready; ready at core-boot-done"
						echo "READY-ON tunerless"
						echo "READY $t ${core:-?} $(release_pids)"; mem; return 0
					fi
					sleep 1
				done
				echo "no tv-ready within $1 s (core-boot-done at ${core:-?} s, bootd's clock)"
				echo "tvservice (legacy-broadcast): $(release_pids | grep . || echo not running)"
				return 1
			fi
			if no_tv; then
				echo "READY-ON no-tv-service"
				echo "READY $t ${core:-?} none"; mem; return 0
			fi
			if tv=$(late_tv_ready "$end" $LATE_TV_READY_GRACE); then
				echo "tv-ready at $tv s (bootd's clock), after core-boot-done at ${core:-?} s by bootd's own timeout"
				echo "READY-ON tv-ready-late"
				echo "READY $(up) ${core:-?} $(release_pids)"; mem; return 0
			fi
			echo "core-boot-done at ${core:-?} s (bootd's clock) without tvservice's tv-ready in /var/log/bootd.log: bootd's timeout, and none $LATE_TV_READY_GRACE s (x$scale) later"
			echo "tvservice (RELEASE): $(release_pids | grep . || echo not running)"
			echo "$s"
			return 1 ;;
		esac
		sleep 1
	done
	echo "no core-boot-done within $1 s; last status: $s"
	return 1
}
# Graphics (scripts/regress's tv-ready step, after boot-done): bootd's log has tvservice's tv-ready,
# within SECONDS: "TVREADY <bootd's time of it>". Headless's ready requires it already. On the same
# evidence as ready, a firmware with no TV service (no_tv) and a tunerless legacy-broadcast
# (fe_tunerless) send none, as on the set: "TVREADY SKIP <why>".
tv_ready() {
	end=$(($(up | cut -d. -f1) + $1))
	while :; do
		log=$(in_webos "grep -E 'generateSignal.*\"name\":\"tv-ready\"' /var/log/bootd.log")
		case $log in *tv-ready*)
			tv=$(printf '%s\n' "$log" | sed -n 's/^[A-Z]*( *\([0-9.]*\)).*/\1/p' | head -n 1)
			echo "TVREADY ${tv:-?}"; return 0 ;;
		esac
		if no_tv; then
			echo "TVREADY SKIP no TV service (neither a tvservice pak nor legacy-broadcast): nothing sends tv-ready"
			return 0
		fi
		if webos5 && fe_tunerless; then
			echo "TVREADY SKIP tunerless: legacy-broadcast's front end did not start (its booting log), so it sends no tv-ready"
			return 0
		fi
		[ "$(up | cut -d. -f1)" -lt $end ] || break
		sleep 2
	done
	echo "no tv-ready in /var/log/bootd.log within $1 s"
	echo "tvservice: $(release_pids | grep . || echo not running)"
	if webos5; then
		echo "legacy-broadcast's booting log ends:"
		in_webos "tail -n 3 /var/log/legacy-broadcast-booting.log"
	fi
	return 1
}
# tvservice still the processes it was at ready (none dead, none respawned) and answering on Luna
# A legacy-broadcast may stop itself: W22O mullet's (04.40.93) tv_sysonoff_checkStopService ends it
# (stopService, exit status 0) about 10 s after tv-ready when the set is idle, and the next call
# starts it again (W23L's runs on demand the same way). lb-exit.sh judges its exits from systemd's
# result for the boot instance and the hub's LSHUB_SRV_EXIT for those it started since; either way
# no crash report may name it.
lb_exits_clean() {
	u=$(in_webos "systemctl show $LB_UNIT -p Result -p ExecMainStatus -p NRestarts -p ActiveState" | tr '\n' ' ')
	echo "$LB_UNIT: ${u:-no answer from systemd}"
	lb_unit_clean "$u" || return 1
	# the hub's log rotates within minutes (messages, messages.0.gz, ...): every file of it
	in_webos 'for f in /var/log/messages*; do case $f in *.gz) zcat $f ;; *) cat $f ;; esac; done | grep LSHUB_SRV_EXIT' |
		lb_hub_exits_clean || return 1
	in_webos "ls /var/log/reports/librdx /var/log/crashd 2>/dev/null" | lb_crash_free
}
lb_call() { # the pids read once: servicemanager's policy may close it again right after the call
	r=$(wt $((30 * scale)) luna-send -n 1 luna://com.webos.service.legacybroadcast.broadcast/getCurrentChannel '{}' </dev/null 2>&1)
	p=$(release_pids)
	echo "legacybroadcast.broadcast getCurrentChannel: $r; pids now $p"
	echo "$r" | tr -d ' ' | grep -q '"returnValue":' && [ -n "$p" ]
}
lb_stopped_itself() { # PIDS
	lb_exits_clean || return 1
	echo "pids $1 stopped themselves (exit status 0); a call starts it again:"
	lb_call
}
# PIDS (at ready) gone and others running: it stopped itself and a call since (app-calls) started
# it again. Only legacy-broadcast does that, never tvservice (RELEASE).
lb_started_again() { # PIDS NOW
	for p in $(echo "$1" | tr ',' ' '); do
		case ",$2," in *",$p,"*) echo "pid $p still runs beside new ones"; return 1 ;; esac
	done
	if [ -n "$(in_webos 'pidof RELEASE')" ]; then
		echo "RELEASE (tvservice) runs as new pids: respawned"; return 1
	fi
	lb_exits_clean || return 1
	echo "pids $1 stopped themselves (exit status 0), started again since as $2:"
	lb_call
}
tvservice() {
	now=$(release_pids)
	echo "tvservice (RELEASE or legacy-broadcast): pids at ready ${1:-?}, now ${now:-none}"
	r=$(wt $((10 * scale)) luna-send -n 1 luna://com.webos.service.tv.systemproperty/getSystemInfo '{"keys":["modelName"]}' </dev/null 2>&1)
	echo "tv.systemproperty getSystemInfo: $r"
	if ! echo "$r" | tr -d ' ' | grep -q '"returnValue":true'; then
		echo "TVSERVICE FAIL"; return 1
	elif [ -n "$now" ] && [ "$now" = "$1" ]; then
		echo "TVSERVICE PASS"
	elif [ "$1" = none ] && [ -z "$now" ] && no_tv; then
		echo "TVSERVICE PASS (no TV service in this firmware; tvservicemock answers)"
	elif [ -z "$now" ] && [ -n "$1" ] && lb_stopped_itself "$1"; then
		echo "TVSERVICE PASS (stopped itself, started again on call)"
	elif [ -n "$now" ] && [ -n "$1" ] && [ "$1" != none ] && lb_started_again "$1" "$now"; then
		echo "TVSERVICE PASS (stopped itself, started again by a call since)"
	else
		echo "TVSERVICE FAIL"; return 1
	fi
}
# Quick Start+ (docs/dev/architecture/suspend.md): the firmware offers it where tvpowerd opens /dev/lgib
# (W15M on; WT1H's has no such string) and the model where tvservice's instantBooting says so (webOS 26
# and later: the config service's tv.model.instantBoot, tv.systemproperty being tvservicemock). The
# setting is on, and the set out of factory state (systemproperty checkFactoryState: tvpowerd
# refuses the suspend in it).
standby_prep() {
	if ! in_webos "grep -q /dev/lgib /usr/sbin/tvpowerd"; then
		echo "STANDBY SKIP: tvpowerd has no /dev/lgib (no Quick Start+ on this firmware)"; return 0
	fi
	# the model's (ToolOpt7's instant boot, as tvservice gives it to tvpowerd): "quickStartPlus"
	# (webOS 3 on) or "true" (webOS 2); W15M's 42LF652V-ZA says "false"
	ib=$(in_webos "luna-send -n 1 luna://com.webos.service.tv.systemproperty/getProperties '{\"keys\":[\"instantBooting\"]}'")
	# webOS 26 (release 11) and later: tv.systemproperty is tvservicemock, which knows neither instantBooting nor
	# checkFactoryState (ERROR_06). The same ToolOpt7 value is the config service's
	# tv.model.instantBoot, and the factory state is factorymanager's (where tvpowerd asks for it).
	case $(echo "$ib" | tr -d ' ') in *'"errorCode":"ERROR_06"'*)
		ib=$(in_webos "luna-send -n 1 luna://com.webos.service.config/getConfigs '{\"configNames\":[\"tv.model.instantBoot\"]}'")
		ib=$(echo "$ib" | tr -d ' ' | sed 's/"tv.model.instantBoot"/"instantBooting"/') ;;
	esac
	case $(echo "$ib" | tr -d ' ') in
	*'"instantBooting":"quickStartPlus"'*|*'"instantBooting":"true"'*) ;;
	*) echo "STANDBY SKIP: the model has no Quick Start+ (instantBooting: $ib)"; return 0 ;;
	esac
	r=$(in_webos "luna-send -n 1 luna://com.webos.settingsservice/setSystemSettings '{\"category\":\"option\",\"settings\":{\"quickStartMode\":\"on\"}}'")
	echo "quickStartMode on: $r"
	f=$(in_webos "luna-send -n 1 luna://com.webos.service.tv.systemproperty/getProperties '{\"keys\":[\"checkFactoryState\"]}'")
	case $(echo "$f" | tr -d ' ') in *'"errorCode":"ERROR_06"'*)
		f=$(in_webos "luna-send -n 1 luna://com.webos.service.factorymanager/getFactoryOpt '{\"keys\":[\"checkFactoryState\"]}'") ;;
	esac
	echo "checkFactoryState: $f"
	echo "$r" | tr -d ' ' | grep -q '"returnValue":true' || { echo "STANDBY FAIL: quickStartMode not set"; return 1; }
	echo "$f" | tr -d ' ' | grep -q '"checkFactoryState":"false"' || { echo "STANDBY FAIL: factory state"; return 1; }
	# no tvservice process running is valid (webOS 6's legacy-broadcast stops itself when idle): "-"
	p=$(release_pids)
	echo "STANDBY READY ${p:--} $(in_webos 'pidof tvpowerd')"
}
# tvpower's power state as the changes come, not as a poll sees them: luna-watch.sh keeps a
# subscription's replies, each with the guest's uptime, in PW (a Screen Saver that lasts a fraction
# of a second is in it). power_watch SECS starts it and waits for the first reply, power_unwatch
# ends it (and the saver_watch ones); power_states prints "UPTIME STATE idle|busy" for each reply
# (spaces out of the state: ScreenSaver; busy while a transition is processing).
PW=/tmp/power-watch
BW=/tmp/broadcast-watch
VW=/tmp/video-watch
# luna_watch SECS FILE URI: tests/regress/luna-watch.sh, until its first reply
luna_watch() {
	in_webos "rm -f $2 $2.pid"
	webos-enter sh -c "sh /mnt/host/tests/regress/luna-watch.sh $1 $2 $3 </dev/null >/dev/null 2>&1 &" </dev/null
	n=0
	while [ $n -lt $((10 * scale)) ]; do n=$((n + 1))
		in_webos "test -s $2" && return 0
		sleep 1
	done
	return 1
}
power_watch() { luna_watch "$1" $PW luna://com.webos.service.tvpower/power/getPowerState; }
power_unwatch() { in_webos "for f in $PW $BW $VW; do kill \$(cat \$f.pid 2>/dev/null) 2>/dev/null; done; true" >/dev/null; }
# What screenmanager decides on (W20O's: it ends a Screen Saver when a window is in both): the
# window states utp.broadcast gives it, and the compositor's full-screen video windows.
saver_watch() {
	luna_watch "$1" $BW luna://com.webos.service.utp.broadcast/getScreenSaverStatus
	luna_watch "$1" $VW luna://com.webos.surfacemanager/getForegroundVideoWindow
}
# the last reply in watch file $1 that came by uptime $2, on one line, spaces out (a reply may
# span lines, the compositor's does: one starts with "{" in its first column)
last_reply() {
	in_webos "cat $1" | awk -v t="$2" '{
		s = $0; sub(/^[0-9.]+ /, "", s)
		if (s ~ /^\{/) { if (cur != "" && at + 0 <= t + 0) l = cur; cur = s; at = $1 } else cur = cur s
	} END { if (cur != "" && at + 0 <= t + 0) l = cur; print l }' | tr -d ' \t'
}
# the window screenmanager sees playing at uptime $1: in utp.broadcast's last reply by then
# "unblocked", and full screen in the compositor's; or nothing
playing_at() {
	vw=$(last_reply $VW "$1" | sed 's/"displayOutput":{[^}]*}//g' | tr '}' '\n' | grep '"fullScreen":true')
	last_reply $BW "$1" | tr '}' '\n' | grep '"windowStatus":"unblocked"' |
		sed -n 's/.*"windowId":"\([^"]*\)".*/\1/p' | while read -r w; do
			echo "$vw" | grep -q "\"windowId\":\"$w\"" && { echo "$w"; break; }
		done
}
power_states() {
	in_webos "cat $PW" | tr -d ' ' | awk '{
		i = index($0, "{")
		if (i > 1 && match($0, /"state":"[^"]*"/))
			print substr($0, 1, i - 1), substr($0, RSTART + 9, RLENGTH - 10), ($0 ~ /"processing"/ ? "busy" : "idle")
	}'
}
# the uptime of the first reply with state $1 (spaces out) and nothing processing at or after $2
# in the states on stdin, or nothing
state_at() { awk -v w="$1" -v a="$2" '$2 == w && $3 == "idle" && $1 + 0 >= a + 0 { print $1; exit }'; }
# the lines of /var/log/messages matching the regular expression $1 from guest uptime $2 on (the
# PmLog line's first bracket), the last rotated file's too (PmLog rotates it, W20O: gzip)
log_since() {
	in_webos "{ zcat /var/log/messages.0.gz 2>/dev/null; cat /var/log/messages.0 /var/log/messages 2>/dev/null; } | grep -a -E '$1'" |
		awk -v t="$2" '{ if (match($0, /\[ *[0-9.]+\]/) && substr($0, RSTART + 1, RLENGTH - 2) + 0 >= t + 0) print }'
}
# Two screen-saver rounds as a set idling at Home has them (the second request of webOS 27's
# built-in saver once stayed in Screen Saver Ready, and tvpower then refused every power call as
# busy); the standby that follows is the power-off after them. $2 is 1 where the firmware's input
# app ends a saver of its own accord (tv-expect's screensaver gate): a client's NACK in tvpowerd's
# log and no Screen Saver is then that firmware's own answer, SKIP; without the gate it fails.
# A Screen Saver the firmware itself ends before the step does fails, with the seconds it lasted,
# unless $3 is 1 (tv-expect's screensaver screenmanager: the firmware's screenmanager ends a saver
# whenever a full-screen window plays) and that is what ended it: then SKIP, naming the window
# utp.broadcast had unblocked and the compositor full screen by then (saver_watch; at Home over
# Live TV the saver closes Home, Live TV comes back full screen and re-tunes, and its window is
# unblocked, signal or not) and, where PmLog keeps it, tvpowerd's TURNON_SENDER. $4 is 1 where
# the firmware's AcbService ends it (tv-expect's screensaver acb: its ScreenSaverMgr calls
# turnOnScreen once Live TV plays again behind the saver): tvpowerd's TURNON_SENDER is
# com.webos.service.acb.client and AcbService's own log has utp.broadcast's setPlayState "playing"
# since the request (webOS 4's utp.broadcast has no getScreenSaverStatus to read windows from).
screensaver() {
	limit=${1:-60}
	gate=${2:-0}
	manager=${3:-0}
	acb=${4:-0}
	# tvpowerd's CLIENT_RESPONSE and TURNON_SENDER, which the gate and the sender check read, reach
	# /var/log/messages on webOS 5 and later only with libPmLogLib's dev mode on (as standby_watch)
	in_webos "/usr/libexec/beanjar/pmlog-devmode" >/dev/null 2>&1
	round=0
	while [ $round -lt 2 ]; do round=$((round + 1))
		power_watch $((2 * limit + 30)) || { echo "SCREENSAVER FAIL: no power state subscription"; return 1; }
		[ "$manager" = 1 ] && saver_watch $((2 * limit + 30))
		t0=$(up)
		r=$(in_webos "luna-send -n 1 luna://com.webos.service.tvpower/power/turnOnScreenSaver '{}'" | tr -d ' \n')
		case $r in
		*'"returnValue":true'*) ;;
		*'Unknown method'*|*'Service does not exist'*) power_unwatch; echo "SCREENSAVER SKIP: $r"; return 0 ;;
		*) power_unwatch; echo "SCREENSAVER FAIL: request $round: $r"; return 1 ;;
		esac
		end=$(($(up | cut -d. -f1) + limit))
		while :; do
			saver=$(power_states | state_at ScreenSaver "$t0")
			[ -z "$saver" ] || break
			if [ "$gate" = 1 ]; then
				nack=$(log_since 'CLIENT_RESPONSE.*clientName: [^,]*(livetv|acb)[^,]*, set NACK' "$t0" | tail -n 1)
				if [ -n "$nack" ] && [ -z "$(log_since 'CurrentState: Screen Saver' "$t0")" ]; then
					power_unwatch
					echo "SCREENSAVER SKIP: the firmware's input app declines a screen saver of its own accord (DisplayVideoModel.qml closeScreenSaver), tvpowerd: $(echo "$nack" | sed 's/^.*CLIENT_RESPONSE {} //' | cut -c1-120)"
					return 0
				fi
			fi
			if [ "$(up | cut -d. -f1)" -ge $end ]; then
				s=$(in_webos "luna-send -n 1 luna://com.webos.service.tvpower/power/getPowerState '{}'" | tr -d ' \n')
				power_unwatch
				echo "SCREENSAVER FAIL: request $round: no Screen Saver in $limit s: $s"; return 1
			fi
			sleep 1
		done
		on=$(awk -v a="$saver" -v b="$t0" 'BEGIN { printf "%.1f", a - b }')
		# a firmware that ends the saver does it within a second (W20L: 0.3 s on a Pi 4, 0.7 s on
		# a ROCK Pi 4); the poll above may see the saver before that, so the saver gets HOLD s
		# before the step ends it, or the step's turnOnScreen races the firmware's
		hold=$(awk -v s="$saver" -v h="$((3 * scale))" 'BEGIN { print s + h }')
		while :; do
			gone=$(power_states | state_at Active "$saver")
			[ -z "$gone" ] || break
			awk -v u="$(up)" -v h="$hold" 'BEGIN { exit !(u + 0 >= h + 0) }' && break
			sleep 1
		done
		if [ -n "$gone" ] && awk -v a="$gone" -v b="$saver" 'BEGIN { exit !(a + 0 > b + 0) }'; then
			lasted=$(awk -v a="$gone" -v b="$saver" 'BEGIN { printf "%.2f", a - b }')
			# tvpowerd's TURNON_SENDER (webOS 5) names who ended it, where PmLog keeps it (a full log)
			by=$(log_since 'tvpowerd TURNON_SENDER .*sender: ' "$t0" | head -n 1 | sed 's/^.*sender: *//' | tr -d ' \r')
			# AcbService (webOS 4, where utp.broadcast has no window states to watch) ends it when a
			# broadcast pipeline plays again: its own log has the setPlayState that says so, and
			# tvpowerd names it as the sender
			if [ "$acb" = 1 ] && [ "$by" = com.webos.service.acb.client ]; then
				play=$(log_since 'AcbService::setPlayState\] is called by "com.webos.service.utp.broadcast".*"playState":"playing"' "$t0" | head -n 1 | sed 's/^.*payload : //' | cut -c1-120)
				if [ -n "$play" ]; then
					power_unwatch
					echo "SCREENSAVER SKIP: the firmware's AcbService ends a screen saver once Live TV plays again behind it (ScreenSaverMgr::turnOnScreen after utp.broadcast's setPlayState playing): ended after $lasted s, tvpowerd TURNON_SENDER $by, $play"
					return 0
				fi
			fi
			if [ "$manager" = 1 ]; then
				# the window states by a second after the end, once the watches (still running) have
				# them: a watch's time is when it read the reply, not when the reply was sent
				by1=$(awk -v g="$gone" 'BEGIN { print g + 1 }')
				while awk -v u="$(up)" -v t="$by1" 'BEGIN { exit !(u + 0 < t + 0.5) }'; do sleep 1; done
				power_unwatch
				w=$(playing_at "$by1")
				if [ -n "$w" ] && { [ -z "$by" ] || [ "$by" = com.webos.service.screenmanager ]; }; then
					echo "SCREENSAVER SKIP: the firmware's screenmanager ends a screen saver over a full-screen playing window (Live TV's, back once the saver closes Home): ended after $lasted s, $w unblocked (utp.broadcast) and full screen${by:+, tvpowerd TURNON_SENDER $by}"
					return 0
				fi
				echo "broadcast windows: $(last_reply $BW "$by1" | cut -c1-300)"
				echo "video windows: $(last_reply $VW "$by1" | cut -c1-300)"
			fi
			power_unwatch
			echo "SCREENSAVER FAIL: request $round: the Screen Saver (after $on s) was ended by the firmware $lasted s later${by:+ (by $by)}, not by the step"
			return 1
		fi
		t1=$(up)
		r=$(in_webos "luna-send -n 1 luna://com.webos.service.tvpower/power/turnOnScreen '{}'" | tr -d ' \n')
		end=$(($(up | cut -d. -f1) + limit))
		while :; do
			back=$(power_states | state_at Active "$t1")
			[ -z "$back" ] || break
			if [ "$(up | cut -d. -f1)" -ge $end ]; then
				s=$(in_webos "luna-send -n 1 luna://com.webos.service.tvpower/power/getPowerState '{}'" | tr -d ' \n')
				power_unwatch
				echo "SCREENSAVER FAIL: round $round: not Active $limit s after turnOnScreen ($r): $s"; return 1
			fi
			sleep 1
		done
		power_unwatch
		off=$(awk -v a="$back" -v b="$t1" 'BEGIN { printf "%.1f", a - b }')
		echo "SCREENSAVER $round $on $off"
	done
	echo "SCREENSAVER PASS"
}
standby_watch() {
	# audiod's PmLog lines reach /var/log/messages only with libPmLogLib's client whitelist off
	# (pmlog-devmode, in every process at once) and its context at info (W20O's default shows the NL_*
	# records only; PMLOG_DEBUG does both at boot)
	in_webos "/usr/libexec/beanjar/pmlog-devmode; PmLogCtl def audiod info; PmLogCtl set audiod info" >/dev/null 2>&1
	webos-enter sh -c "sh /mnt/host/tests/regress/standby-watch.sh $1 $(up | cut -d. -f1) /mnt/host/out/regress/standby-evidence.txt $2 </dev/null >/dev/null 2>&1 &" </dev/null
	echo WATCHING
}
guest_reboot() {
	webos-enter sh -c "(sync; sleep 1; reboot -f) </dev/null >/dev/null 2>&1 &" </dev/null
	echo "REBOOT requested"
}
power_off() {
	webos-enter sh -c "(sleep 1; luna-send -n 1 luna://com.webos.service.tvpower/power/powerOff '{\"reason\":\"remoteKey\"}') </dev/null >/dev/null 2>&1 &" </dev/null
	echo "POWEROFF requested"
}
# The resume: from the micom's wake line (lgemu's "power key on the wake line", dmesg) to tvpowerd's
# Suspend -> Active (PmLog's NL_POWER_STATE, or its POWER_STATE "current(Active)" line on webOS 3;
# the last one is the resume's; its [seconds] are the same monotonic clock).
# every pid of the comma-joined set $1 ("-" or empty: none) is in the set $2; pids that came up
# since do not matter (a tvservice that stops itself when idle starts again on the next call)
pids_kept() {
	[ -n "$1" ] && [ "$1" != - ] || return 0
	for p in $(echo "$1" | tr , ' '); do
		case ",$2," in *",$p,"*) ;; *) return 1 ;; esac
	done
}
resumed() {
	limit=${3:-30}
	end=$(($(up | cut -d. -f1) + limit))
	while :; do
		s=$(in_webos "luna-send -n 1 luna://com.webos.service.tvpower/power/getPowerState '{}'")
		case $s in *'"Active"'*) break ;; esac
		[ "$(up | cut -d. -f1)" -lt $end ] || { echo "not Active $limit s after the wake: $s"; return 1; }
		sleep 1
	done
	wake=$(dmesg | sed -n -e 's/^[^[]*\[ *\([0-9.]*\)\].*power key on the wake line: the SoC wakes.*/\1/p' -e 's/^[^[]*\[ *\([0-9.]*\)\].*the latched power key wakes the SoC.*/\1/p' | tail -n 1)
	# PmLog writes its file a little after the state changes, and may rotate it (W19P: gzip):
	# give it up to 5 s, and look in the last rotated file too
	i=0; while [ $i -lt $((6 * scale)) ]; do i=$((i + 1))
		active=$(in_webos "grep -a -E 'NL_POWER_STATE.*\"old\":\"Suspend\",\"new\":\"Active\"|tvpowerd POWER_STATE.*current\\(Active\\), processing\\(\\)' /var/log/messages.0 /var/log/messages 2>/dev/null; zcat /var/log/messages.0.gz 2>/dev/null | grep -a -E 'NL_POWER_STATE.*\"new\":\"Active\"'" |
			sed -n 's/^[^[]*\[\([0-9.]*\)\].*/\1/p' |
			awk '$1 + 0 > m + 0 { m = $1 } END { print m }')
		[ -n "$active" ] && awk -v a="$active" -v w="$wake" 'BEGIN { exit !(a + 0 > w + 0) }' && break
		sleep 1
	done
	now=$(release_pids)
	pd=$(in_webos 'pidof tvpowerd')
	r=$(in_webos "luna-send -n 1 luna://com.webos.service.tv.systemproperty/getSystemInfo '{\"keys\":[\"modelName\"]}'")
	echo "power state: $s"
	echo "wake line at ${wake:-?} s, Active at ${active:-?} s (guest clock)"
	echo "tvservice (RELEASE): pids before ${1:-?}, now ${now:-none}; tvpowerd before ${2:-?}, now ${pd:-none}"
	echo "tv.systemproperty getSystemInfo: $r"
	if pids_kept "$1" "$now" && [ -n "$pd" ] && [ "$pd" = "$2" ] && echo "$r" | tr -d ' ' | grep -q '"returnValue":true'; then
		echo "RESUMED $(awk -v a="$active" -v w="$wake" 'BEGIN { if (a != "" && w != "") printf "%.2f", a - w; else print "?" }')"
	else
		echo "RESUME FAIL"; return 1
	fi
}
# webOS 3.5's Home Auto Launch shows the launcher by itself for a few seconds after the first app
# (W17H: about 26-34 s after boot), and a HOME key then hides it; the screenshot step presses
# HOME once that has passed (the other targets' compositors answer "none" by then). A compositor
# without getCurrentState gives no state and is not waited for. webOS 4.5's Home (W19P's
# com.webos.app.fullhome) is a window of type HOME over the first app, with the compositor's state
# "none"; it comes up by itself after boot and stays (every regress run on record: still there 60 s
# on), so it is not waited for either. Such a window, or a Home still shown at the end of SECONDS:
# "HOMESHOWN", and the host presses HOME twice (hide, show).
home_shown() {
	s=$(wt $((10 * scale)) luna-send -n 1 luna://com.webos.surfacemanager/getCurrentState '{}' </dev/null 2>/dev/null | tr -d ' \n')
	state=$(printf %s "$s" | sed -n 's/.*"currentState":"\([^"]*\)".*/\1/p')
	[ "$state" = home ] && return 0
	w=$(wt $((10 * scale)) luna-send -n 1 luna://com.webos.surfacemanager/getForegroundAppInfo '{}' </dev/null 2>/dev/null)
	case $w in *_WEBOS_WINDOW_TYPE_HOME*) state=home-window; return 0 ;; esac
	return 1
}
home_idle() {
	end=$(($(up | cut -d. -f1) + $1))
	while home_shown; do
		if [ "$state" = home-window ] || [ "$(up | cut -d. -f1)" -ge $end ]; then
			echo "HOMESHOWN $(up) $state"; return 0
		fi
		sleep 1
	done
	echo "HOMEIDLE $(up) ${state:-n/a}"
}
# The bring-up checklist's facts (scripts/regress's checklist step; tests/regress/lib/checklist.py
# judges them on the host, docs/dev/guides/build.md "Bring-up checklist"). Facts only, one "name=value" per
# line, a name repeated for a list. This half runs in the initramfs (its busybox: no wc or sort):
# the kernel, the modules boot.conf loads and their vermagic, the taint, and the kernel log's
# lines that matter (stale modules, Upstart's word on tvservice, mount-readwrite and any job killed
# by a crash signal); then the webOS half below.
checklist() {
	echo "kernel=$(uname -r)"
	echo "tainted=$(cat /proc/sys/kernel/tainted)"
	soc=$(sed -n 's/^SOC_MODULES="\(.*\)"$/\1/p' /host/boot.conf)
	for m in lgemu $soc; do
		name=$(echo $m | tr - _)
		grep -q "^$name " /proc/modules && st=loaded || st=absent
		vm=$(grep -a -o 'vermagic=[^[:cntrl:]]*' /lib/modules/$m.ko 2>/dev/null | head -n 1 | cut -d= -f2 | cut -d' ' -f1)
		echo "module=$m $st ${vm:-none}"
	done
	dmesg | grep -E 'disagrees about version|Unknown symbol|version magic|i2c adapter has no name|i2c_adapters: cannot register|init: tvservice |init: mount-readwrite [a-z-]* *process .*(terminated|killed)|killed by (SEGV|ABRT|BUS|ILL|FPE|TRAP|SYS) signal' |
		sed 's/^\[[^]]*\] *//; s/^/dmesg=/' | head -n 60
	# each stock media plugin file: ours where the file webOS sees is the soc layer's (the layers are
	# overlayfs lower directories, the soc layer's image at /run/layers/soc), stock where it is
	# another, absent where there is none
	for p in $(echo "${2:--}" | tr , ' '); do
		[ "$p" = - ] && continue
		if [ ! -e "/webos/$p" ]; then st=absent
		elif [ -f "/run/layers/soc/$p" ] &&
			[ "$(sha256sum < "/webos/$p")" = "$(sha256sum < "/run/layers/soc/$p")" ]; then st=ours
		else st=stock; fi
		echo "media_file=$p $st"
	done
	webos-enter env TIME_SCALE=$scale sh /mnt/host/tests/regress/guest.sh checklist-webos "${1:-0}" "${3:--}" </dev/null 2>&1
	echo "CHECKLIST FACTS END"
}
# The app bootd launched first, from its log $1. webOS 5's bootd keeps its first app's id as the
# template (its log: "Set first action (Input App) appId (${Last Input App})") and getBootStatus
# answers firstAppId "": the id of its launch request with "boot":true among the params. Those are
# a JSON object in bootd's serialiser's key order: "boot" first, or last when bootd adds a "locale"
# (W25P queue on a slow boot: {"signals":..,"locale":..,"boot":true}). An NMRM set's bootd
# (MODEL_NMRM: NmrmBootSequencer's doNmrmAppLaunching) launches Home without boot params and also
# answers firstAppId "" ("Set firstApp() Launched."): its log's "Set first action (Nmrm App) appId
# (com.webos.app.home)".
firstapp_launch() {
	{ sed -n '/Request : {"id":"[^"]*",.*"params":{.*"boot":true/s/.*Request : {"id":"\([^"]*\)",.*/\1/p' "$1"
		sed -n 's/.*Set first action (Nmrm App) appId (\([^)]*\)).*/\1/p' "$1"; } 2>/dev/null | head -n 1
}
# The webOS half (the firmware's busybox, which has dd and od): what tvservice and the settings say
# (model name, broadcast system, country, groups, service country), tvconfig's selectors (webOS 3
# on), bootd's first app, the EEPROM's Last_Input_info DB mark at offset $1 (the disk whose serial
# is "eeprom"), mount-readwrite's end (its flag file, the pm_freeze_timeout it writes, preload/
# where it reads it), crash reports and core files.
checklist_webos() {
	if timeout -t 1 true 2>/dev/null; then T="timeout -t"; else T=timeout; fi
	lq() { $T $((20 * scale)) luna-send -n 1 "$@" </dev/null 2>&1 | tr -d '\n'; }
	echo "sysinfo=$(lq luna://com.webos.service.tv.systemproperty/getSystemInfo \
		'{"keys":["modelName","tvSystemName","contiLangCountry","boardType"]}')"
	echo "settings=$(lq luna://com.webos.settingsservice/getSystemSettings \
		'{"category":"option","keys":["country","countryGroup","smartServiceCountryCode2","smartServiceCountryCode3"]}')"
	echo "bootstatus=$(lq luna://com.webos.bootManager/getBootStatus '{}')"
	# luna-prefs' system properties: all or nothing, storageCapacity from mmcblk0's /proc/partitions line
	echo "sysprops=$(lq luna://com.palm.preferences/systemProperties/getAllSysProperties '{}')"
	# the board name behind boardType: what RELEASE.cfg says, and what nyx makes of it
	echo "main_board=$(sed -n 's/^eMainBoardType,//p' /mnt/lg/model/RELEASE.cfg 2>/dev/null | head -n 1)"
	echo "nyx_board_type=$(nyx-cmd DeviceInfo query board_type 2>&1 | tr '\n' ' ' | sed -n 's/.*\(Error [0-9]* in executing query\).*/\1/p;t;s/^ *\([A-Za-z0-9_]*\) *$/\1/p' | head -n 1)"
	echo "firstapp_launch=$(firstapp_launch /var/log/bootd.log)"
	for f in continentname rmmgroup rmmcountry; do
		[ -f /var/run/tvconfig/selectors/$f ] && echo "tvconfig_$f=$(cat /var/run/tvconfig/selectors/$f)"
	done
	echo "cmdline_model=$(tr ' ' '\n' </proc/cmdline | sed -n 's/^modelName=//p' | head -n 1)"
	# a global firmware's broadcast line is the board's: nyx-option-gen's (webOS 6)
	n=/tmp/var/run/tvconfig/nyx/tv.nyx.json
	[ -f $n ] && echo "nyx_system=$(sed -n 's/.*"tvBroadcastSystem": *"\([A-Z]*\)".*/\1/p' $n)"
	if [ "${1:-0}" != 0 ]; then
		e=
		for b in /sys/block/vd*; do [ "$(cat $b/serial 2>/dev/null)" = eeprom ] && e=/dev/${b##*/}; done
		mark=$([ -n "$e" ] && dd if=$e bs=1 skip=$(($1)) count=4 2>/dev/null | od -An -tx1 | tr -d ' \n')
		echo "lastinput=$1 ${mark:-unread}"
	fi
	if [ -d /run/systemd/system ]; then  # systemd (webOS 5): the unit's own state, its script
		st=$(systemctl show -p ActiveState --value mount-readwrite.service)/$(systemctl show -p Result --value mount-readwrite.service)
		echo "mrw_status=systemd $st"
		[ "$st" = active/success ] && echo "mrw_flag=mount-readwrite.service yes" || echo "mrw_flag=mount-readwrite.service no"
		conf=/etc/systemd/system/scripts/mount-readwrite.sh
	else
	echo "mrw_status=$(initctl status mount-readwrite 2>&1)"
	flag=$(initctl get-env RWMOUNT_FLAG 2>/dev/null)
	flag=${flag:-/tmp/mount-readwrite.conf.done}
	[ -e "$flag" ] && echo "mrw_flag=$flag yes" || echo "mrw_flag=$flag no"
	conf=/etc/init/mount-readwrite.conf
	fi
	want=$(sed -n 's/.*echo *\([0-9]*\) *> *\/sys\/power\/pm_freeze_timeout.*/\1/p' $conf | head -n 1)
	echo "pm_freeze_timeout=${want:-none} $(cat /sys/power/pm_freeze_timeout 2>/dev/null || echo missing)"
	grep -qE 'APPS_PRELOAD_PATH=|find /mnt/lg/appstore/preload' $conf && need=needed || need=unused
	[ -d /mnt/lg/appstore/preload ] && echo "preload=$need yes" || echo "preload=$need no"
	for d in /var/log/reports/librdx /var/log/crashd /var/spool/rdxd/pending /var/spool/rdxd/uploaded; do
		ls -1 $d 2>/dev/null | sed "s|^|crash=$d/|"
	done
	echo "core_pattern=$(cat /proc/sys/kernel/core_pattern)"
	# not webOS 5's initctl shim's event files (/tmp/<event>: /tmp/core-boot-done)
	ls -1d /core* /tmp/core* /var/log/core* /home/root/core* 2>/dev/null | grep -v '^/tmp/core-boot-done$' | sed 's/^/core=/'
	# the plugin file and rank each picked element ($2: KIND=ELEMENT, comma-joined) resolves to,
	# by the firmware's gst-inspect-1.0 over a registry of its own (the media stack's untouched)
	[ "${2:--}" = - ] && return 0
	command -v gst-inspect-1.0 >/dev/null 2>&1 || { echo "media_inspect=none"; return 0; }
	for kv in $(echo "$2" | tr , ' '); do
		i=$(GST_REGISTRY=/tmp/regress-media-registry.bin $T $((60 * scale)) gst-inspect-1.0 "${kv#*=}" 2>/dev/null)
		f=$(echo "$i" | sed -n 's/^[[:space:]]*Filename:*[[:space:]]*//p' | head -n 1)
		r=$(echo "$i" | sed -n 's/^[[:space:]]*Rank:*[[:space:]]*//p' | head -n 1)
		echo "media_pick=${kv%%=*} ${kv#*=} ${f:-none} ${r:-none}"
	done
}
if [ "$step" = checklist-webos ]; then
	checklist_webos "$2" "$3"
	exit 0
fi
# the step's stdin: none, but where the host settles the step on its output (REGRESS_STREAM's
# app-install and app-remove: tv.sh's dev_call waits for the host's word on it)
in=/dev/null
case $REGRESS_STREAM:$step in 1:app-install|1:app-remove) in=/proc/self/fd/0 ;; esac
run_step() {
case $step in
boot) boot "${2:-300}" ;;
ready) ready "${2:-300}" ;;
tv-ready) tv_ready "${2:-60}" ;;
wam) wam ;;
fence) wt $((60 * scale)) sh /mnt/host/tests/regress/fence/fence-state.sh </dev/null ;;
bootd-ps) wt $((20 * scale)) sh -c 'ps -eo pid,ppid,user,group,stat,rss,etime,args 2>&1 || ps' </dev/null ;;
bootd-stall) wt $((90 * scale)) sh /mnt/host/tests/regress/bootd-stall.sh $2 $3 </dev/null ;;
tvservice) tvservice "$2" ;;
home-idle) home_idle "${2:-60}" ;;
standby-prep) standby_prep ;;
screensaver) screensaver "$((${2:-60} * scale))" "${3:-0}" "${4:-0}" "${5:-0}" ;;
power-off) power_off ;;
standby-watch) standby_watch "$((${2:-150} * scale))" "$3" ;;
reboot) guest_reboot ;;
resumed) resumed "$2" "$3" "$4" ;;
checklist) checklist "$2" "$3" "$4" ;;
idle-cpu) idle_cpu "${2:-30}" "${3:-2}" ;;
idle-threads) idle_threads "$2" "${3:-10}" ;;
check-m1) webos-enter env TIME_SCALE=$scale sh /mnt/host/guest/scripts/check-m1.sh "${3:-10}" "$2" </dev/null ;;
app-calls) webos-enter env TIME_SCALE=$scale sh /mnt/host/tests/regress/tvservice/app-calls.sh "$2" </dev/null ;;
luna-info) webos-enter env TIME_SCALE=$scale sh /mnt/host/tests/regress/tv.sh luna-info </dev/null ;;
network) webos-enter env TIME_SCALE=$scale sh /mnt/host/tests/regress/tv.sh network "$2" "$3" </dev/null ;;
app-*) webos-enter env TIME_SCALE=$scale ${REGRESS_STREAM:+REGRESS_STREAM=1} sh /mnt/host/tests/regress/tv.sh "$@" <$in ;;
tee|histogram|capture-screen|capture-vt|gles|audio|unmute|web-log|smp|ndl|acb) webos-enter env TIME_SCALE=$scale sh /mnt/host/tests/regress/tv.sh "$@" </dev/null ;;
*) echo "unknown step $step"; false ;;
esac
}
# REGRESS_STREAM=1 (a `beanjar shell` session, tests/regress/step.py): the output is the session's,
# read by the host as it comes, and so is the exit status; else the files the host waits for
if [ -n "$REGRESS_STREAM" ]; then
	run_step "$@" 2>&1
	exit $?
fi
run_step "$@" > $out/$step.txt 2>&1
echo $? > $out/$step.rc.tmp && mv $out/$step.rc.tmp $out/$step.rc
