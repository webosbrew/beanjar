#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Runs in webOS (guest.sh's bootd-stall step, through webos-enter) when the boot step ended with no
# boot-done and the process list has a defunct resourcemon under bootd (scripts/regress,
# tests/regress/lib/bootdstall.py): the live check of docs/research/w22h-child-watch-stall.md. Reads
# bootd's threads before touching anything, then sends it SIGCHLD and watches for boot-done.
# Prints sections headed "== NAME". Usage: bootd-stall.sh BOOTD_PID ZOMBIE_PID [WAIT_SECONDS]
bootd=$1 zombie=$2 wait=${3:-30}

# the firmware's busybox timeout takes -t before 1.30 and a plain number from webOS 22
if timeout -t 1 true 2>/dev/null; then T="timeout -t"; else T=timeout; fi
# the boot signals as getBootStatus has them, "name=true|false" a line
signals() {
	s=$($T 10 luna-send -n 1 luna://com.webos.bootManager/getBootStatus '{}' 2>/dev/null)
	for k in boot-done rest-boot-done; do
		case "$s" in
		*\"$k\":\ true* | *\"$k\":true*) echo "$k=true" ;;
		*) echo "$k=false" ;;
		esac
	done
}

echo "== zombie"
echo "pid=$zombie ppid=$(sed -n 's/^PPid:[[:space:]]*//p' /proc/$zombie/status 2>/dev/null) state=$(sed -n 's/^State:[[:space:]]*//p' /proc/$zombie/status 2>/dev/null)"
echo "== bootd $bootd threads"
for t in /proc/$bootd/task/*; do
	echo "-- tid $(basename $t) comm=$(cat $t/comm 2>/dev/null) wchan=$(cat $t/wchan 2>/dev/null)"
	grep -E '^(SigBlk|SigCgt|ShdPnd|SigPnd):' $t/status 2>&1
done
echo "== signals before"
signals
echo "== kill -CHLD $bootd"
kill -CHLD $bootd 2>&1
i=0
while [ $i -lt $wait ]; do
	sleep 1
	i=$((i + 1))
	if signals | grep -q '=true'; then break; fi
done
echo "== signals after $i s"
signals
