#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# luna-watch.sh SECS FILE URI: a luna subscription's replies ({"subscribe":true} to URI), one line
# a reply in FILE, each with the guest's uptime at which it came (a state that lasts a fraction of
# a second shows, which a poll once a second misses). Runs in webOS (guest.sh's screensaver step
# starts it there, in the background: tvpower's power state, and what screenmanager decides on)
# and ends after SECS seconds, or when the luna-send whose pid is in FILE.pid is killed.
rm -f "$2" "$2.pid"
: >"$2"
(
	sleep "$1"
	kill "$(cat "$2.pid" 2>/dev/null)" 2>/dev/null
) </dev/null >/dev/null 2>&1 &
{
	luna-send -i "$3" '{"subscribe":true}' </dev/null 2>&1 &
	echo $! >"$2.pid"
	wait $!
} | while IFS= read -r l; do
	# the shell's own read, no process a line: a reader that forks falls a second behind while the
	# set is busy (a multi-line reply, the saver's end), and the time is when the line is read
	read -r u _ </proc/uptime
	echo "$u $l" >>"$2"
done
