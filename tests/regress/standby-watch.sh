#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# standby-watch.sh SECS UPTIME FILE [prepare-suspend]: for SECS seconds, once a second, the lines of
# PmLog's /var/log/messages from guest uptime UPTIME on that name why a power-off does not end in
# the suspend: each kind once, as "UPTIME KIND LINE" in FILE (tests/regress/standby.py's evidence()
# judges them). Runs in webOS (guest.sh's standby-watch starts it there, in the background, before
# the power-off), FILE on the host share: the host reads it while the guest runs, and after the
# guest restarted.
#   active-standby   audiod ACKed Active Standby and its power-off sound ended (for the report)
#   empty-output     audiod muted a previous sound output that is empty
#   mute-false       the reply to that mute was false: audiod never calls powerOff
#   power-state      tvpowerd's NL_POWER_STATE records, each once (for the report; not evidence)
#   prepare-suspend  (4th argument given) tvpowerd's Prepare Suspend timed out, or faultmanager
#                    recorded that timeout with btmngr outstanding
end=$(($(cut -d. -f1 /proc/uptime) + $1))
: >"$3"
rm -f /tmp/standby-watch.seen
kinds=
while [ "$(cut -d. -f1 /proc/uptime)" -lt "$end" ]; do
	{ tail -c 300000 /var/log/messages.0 2>/dev/null; tail -c 600000 /var/log/messages 2>/dev/null; } |
		grep -a -E 'Playback Completed, Now Continue with setting Mute|powerStateMute","value":\{"mute":true,"soundOutput":""\}|ReturnValue received as False|NL_POWER_STATE|Prepare Suspend timeout|faultmanager.*Prepare Suspend' |
		awk -v t="$2" '{ if (match($0, /\[ *[0-9.]+\]/) && substr($0, RSTART + 1, RLENGTH - 2) + 0 >= t + 0) print }' >/tmp/standby-watch.hits
	while IFS= read -r l; do
		case $l in
		*'Playback Completed'*) k=active-standby ;;
		*'"soundOutput":""'*) k=empty-output ;;
		*'ReturnValue received as False'*) k=mute-false ;;
		*NL_POWER_STATE*)
			# every state change of tvpowerd, once each (what the host keeps if the guest restarts)
			grep -qxF "$l" /tmp/standby-watch.seen 2>/dev/null && continue
			echo "$l" >>/tmp/standby-watch.seen
			echo "$(cut -d' ' -f1 /proc/uptime) power-state $(echo "$l" | cut -c1-300)" >>"$3"
			continue ;;
		*) [ -n "$4" ] || continue; k=prepare-suspend ;;
		esac
		case " $kinds " in *" $k "*) continue ;; esac
		kinds="$kinds $k"
		echo "$(cut -d' ' -f1 /proc/uptime) $k $(echo "$l" | cut -c1-300)" >>"$3"
	done </tmp/standby-watch.hits
	sleep 1
done
