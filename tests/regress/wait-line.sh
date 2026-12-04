#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# The guest steps' waits on a stream rather than on a sleep (scripts/regress puts it into the VM's
# share with tests/regress/guest.sh; tests/regress/tv.sh sources it):
#   wait_line SECS TICK CHECK CMD [ARG...]  CMD's output (stdout and stderr: a luna-send -i
#                                         subscription, a tail -F of a log) read as it comes, and
#                                         CHECK (a shell function or command) run with each line
#                                         as its argument, and with "@tick" every TICK seconds
#                                         (0: never) for a condition no stream tells of; the first
#                                         line CHECK answers 0 for ends the wait, status 0. Status
#                                         1 once CMD ends or SECS seconds pass without one. CMD is
#                                         ended either way, and nothing of the wait stays running.
#                                         WL_START (the environment): a command run once CMD has
#                                         started, its output the caller's (what the wait is for:
#                                         an app's launch, after the log's tail is there to see it)
wait_line() {
	wl_s=$1 wl_t=$2 wl_c=$3
	shift 3
	wl_f=/tmp/wait-line.$$.$(cut -d' ' -f1 /proc/uptime)
	: >"$wl_f"
	exec 4>&1
	{
		{ "$@" </dev/null 2>&1 4>&- & echo $! >>"$wl_f"; wait $!; echo @end; } 2>/dev/null &
		if [ "$wl_t" != 0 ]; then
			while sleep "$wl_t"; do echo @tick; done </dev/null 2>/dev/null 4>&- &
			echo $! >>"$wl_f"
		fi
		[ -z "$WL_START" ] || eval "$WL_START" >&4 4>&-
		wait
	} | {
		wl_r=1
		while IFS= read -r wl_l; do
			[ "$wl_l" = @end ] && break
			if $wl_c "$wl_l"; then wl_r=0; break; fi
		done
		kill $(cat "$wl_f") 2>/dev/null
		exit $wl_r
	} &
	wl_j=$!
	# the limit: CMD and the ticker killed after SECS (the watchdog's own output not the step's,
	# so that its leftover sleep does not hold the step's output open)
	(
		sleep "$wl_s"
		kill $(cat "$wl_f") 2>/dev/null
	) </dev/null >/dev/null 2>&1 4>&- &
	wl_w=$!
	wait $wl_j
	wl_r=$?
	kill $wl_w 2>/dev/null
	exec 4>&-
	rm -f "$wl_f"
	return $wl_r
}
#   luna_wait SECS TICK ERE URL           URL's subscription (payload {"subscribe":true}) until an
#                                         answer matches ERE (grep -E), and every TICK seconds a
#                                         one-off ask of URL ({}) for a service that sends no
#                                         change: status 0 once one matches, 1 after SECS seconds
#                                         or when the subscription fails (the hub not up yet)
# Run as a script, sh wait-line.sh luna SECS TICK ERE URL: luna_wait, in webOS (guest.sh's boot
# step, from the initramfs through webos-enter).
lw_check() {
	if [ "$1" = @tick ]; then
		$LW_T 10 luna-send -n 1 "$lw_url" '{}' </dev/null 2>/dev/null | grep -q -E "$lw_ere"
	else
		echo "$1" | grep -q -E "$lw_ere"
	fi
}
luna_wait() {
	lw_ere=$3 lw_url=$4
	if timeout -t 1 true 2>/dev/null; then LW_T="timeout -t"; else LW_T=timeout; fi
	wait_line "$1" "$2" lw_check luna-send -i "$lw_url" '{"subscribe":true}'
}
if [ "${0##*/}" = wait-line.sh ] && [ "$1" = luna ]; then
	shift
	luna_wait "$@"
	exit $?
fi
