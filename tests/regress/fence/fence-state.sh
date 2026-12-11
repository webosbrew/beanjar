#!/bin/sh
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
# Runs in webOS (guest.sh's fence step, through webos-enter) when the boot step finds WebAppMgr not on
# the bus at boot-done (scripts/regress, tests/regress/lib/fencecapture.py): where the compositor and
# WebAppMgr are blocked, and the state of the GPU fences they wait on. The hang this was made for:
# surface-manager-starfish blocks forever in poll() on a virtio-gpu sync_file, WebAppMgr behind it.
# Prints sections headed "== NAME". The host's half is host-backend.py.

echo "== polls"
# which fd each single-fd poll (ARM: poll 168, ppoll 336) of the compositor and WebAppMgr waits on:
# /proc/PID/task/TID/syscall is "NR ARG0 ARG1 ARG2...", the pollfd array at ARG0 (fd, events), the
# timeout at ARG2 (poll) in ms
for n in surface-manager-starfish WebAppMgr; do
	for p in $(pidof $n); do
		for t in /proc/$p/task/*; do
			set -- $(cat $t/syscall 2>/dev/null)
			case "$1" in 168|336) ;; *) continue ;; esac
			[ "$3" = 0x1 ] || continue
			addr=$(printf '%d' "$2")
			fd=$(dd if=/proc/$p/mem bs=1 skip=$addr count=4 2>/dev/null | od -An -tu4 | tr -d ' ')
			ev=$(dd if=/proc/$p/mem bs=1 skip=$((addr + 4)) count=2 2>/dev/null | od -An -tx2 | tr -d ' ')
			echo "$n $p task $(basename $t) $(cat $t/comm) poll fd=$fd events=0x$ev timeout=$4 -> $(readlink /proc/$p/fd/$fd)"
		done
	done
done

echo "== sync_file fds"
for n in surface-manager-starfish WebAppMgr; do
	for p in $(pidof $n); do
		for f in /proc/$p/fd/*; do
			case "$(readlink $f)" in
			*sync_file*) echo "$n $p fd $(basename $f)"; cat /proc/$p/fdinfo/$(basename $f) ;;
			esac
		done
	done
done

echo "== fenceprobe"
# twice: a second look tells a seqno that moved from one that did not
probe=/mnt/host/build/tests/regress/fence/fenceprobe
sm=$(pidof surface-manager-starfish | cut -d' ' -f1)
if [ -x $probe ]; then
	for i in 1 2; do echo "-- look $i"; $probe "${sm:-0}" all 2>&1; done
else
	echo "no $probe (not put into the share, or not built: tests/regress/fence)"
fi

echo "== virtio-gpu"
mount | grep -q debugfs || mount -t debugfs none /sys/kernel/debug 2>&1
for d in /sys/kernel/debug/dri/*/; do
	echo "-- $d $(cat $d/name 2>/dev/null)"
	for f in virtio-gpu-irq-fence virtio-gpu-features; do
		[ -f $d/$f ] && { echo "-- $f"; cat $d/$f; }
	done
done
grep -i virtio /proc/interrupts
dmesg | tail -40
